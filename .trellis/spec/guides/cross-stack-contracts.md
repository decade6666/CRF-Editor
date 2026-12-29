# Cross-Stack Contracts

> **Purpose**: Index of all cross-stack contracts between backend and frontend.

---

## What is a Cross-Stack Contract?

A cross-stack contract is a **shared agreement** between backend and frontend that must be maintained synchronously. Changes to one side require changes to the other.

**Key Characteristics**:
- Shared fixtures or test data
- Synchronized code changes required
- Breaking changes affect both stacks

---

## Active Cross-Stack Contracts

### 1. Column Width Planning

**Contract ID**: `width-planning`

| Aspect | Backend | Frontend |
|--------|---------|----------|
| **File** | `backend/src/services/width_planning.py` | `frontend/src/composables/useCRFRenderer.js` |
| **Purpose** | Calculate column widths for Word export | Render CRF form preview |
| **Shared Fixture** | `backend/tests/fixtures/planner_cases.json` | `frontend/tests/columnWidthPlanning.test.js` |

**Shared Constants**:

```python
# Backend (width_planning.py)
WEIGHT_CHINESE = 2                              # CJK character weight
WEIGHT_ASCII = 1                                # English/number/punctuation weight
FILL_LINE_WEIGHT = 6                            # Fill-line field weight
INLINE_HEADER_FLOOR = WEIGHT_CHINESE * 4        # = 8, short-header floor for inline columns
AVAILABLE_CM = 14.66                            # Available width for normal tables
```

```javascript
// Frontend (useCRFRenderer.js)
const WEIGHT_CHINESE = 2
const WEIGHT_ASCII = 1
const FILL_LINE_WEIGHT = 6
const INLINE_HEADER_FLOOR = WEIGHT_CHINESE * 4  // = 8
const AVAILABLE_CM = 14.66
```

The width classifier on both sides is **code-point driven, not language-detected**: each character
contributes `WEIGHT_CHINESE` when its code point falls in the CJK ranges (basic block, extensions A–I,
compatibility ideographs and their supplement) and `WEIGHT_ASCII` otherwise. The two range tables are
part of this contract — adding or removing a range on one side without the other silently changes
planned widths (locked by `backend/tests/test_width_planning.py` and
`frontend/tests/columnWidthPlanning.pbt.test.js`).

`INLINE_HEADER_FLOOR` is the **per-column minimum demand for inline tables only**.
It protects ≤4-CJK-char headers (e.g. `未查` / `项目` / `单位`) from being squeezed
to a sub-line width by long sibling columns. Both ends apply it inside the same
`max(label_weight, control_weight, INLINE_HEADER_FLOOR)` chain in
`build_inline_column_demands` (Python) / `buildInlineColumnDemands` (JS) so
preview and export agree on column shares. `normal` and `unified` tables keep
their own protections (`max(weight, WEIGHT_ASCII * 4)`) and are NOT affected.

For `日期` / `日期时间` / `时间` fields, the **control weight is the weight of the
rendered placeholder text on both sides** (`render_date_time_placeholder` in
`field_rendering.py` ↔ `renderCtrl` in `useCRFRenderer.js`), so per-format changes
(e.g. hour-only `HH` / `yyyy-MM-dd HH`) automatically re-plan the control column —
see §13 for the format-option contract.

**Contract Rules**:
1. Any change to weight constants must update both files
2. New test cases must be added to shared fixture (regenerate via `frontend/scripts/generatePlannerFixtures.mjs`)
3. Both backend and frontend tests must pass

**Synchronization Checklist**:
- [ ] Update `width_planning.py` constants
- [ ] Update `useCRFRenderer.js` constants
- [ ] Update `field_rendering.py` (backend) and `useCRFRenderer.js` `buildInlineColumnDemands` (frontend) if the floor semantics change
- [ ] Add test case to `generatePlannerFixtures.mjs` (single source of truth) and regenerate `planner_cases.json`
- [ ] Run `backend/tests/test_width_planning.py`
- [ ] Run `frontend/tests/columnWidthPlanning.test.js`

---

### 2. Two-Phase Ordering Algorithm

**Contract ID**: `ordering-algorithm`

| Aspect | Backend | Frontend |
|--------|---------|----------|
| **File** | `backend/src/services/order_service.py` | `frontend/src/composables/useOrderableList.js` |
| **Purpose** | Reorder items avoiding SQLite conflicts | Trigger reorder API calls |

**Algorithm**:

```python
# Backend (order_service.py)
SAFE_OFFSET = 100000  # Avoids unique constraint conflicts

def reorder_items(items: list[dict], target_id: int, new_index: int):
    """
    Phase 1: Shift all items by SAFE_OFFSET
    Phase 2: Set target item to new position
    """
    # Phase 1: Shift
    for item in items:
        item.order_index += SAFE_OFFSET

    # Phase 2: Position
    items[target_id].order_index = new_index
```

**Contract Rules**:
1. Form-field reorder sends the complete scoped permutation as `ordered_ids`; missing, duplicate or foreign IDs retain the existing rejection semantics.
2. The backend handles collision avoidance through the existing two-phase ordering implementation and validates the horizontal-block edit limit (§15) in the same request transaction.
3. Success is HTTP 204 with no body. The designer keeps its accepted optimistic order; failures restore the previous order. Do not expect an updated field list in the response.

**API Contract**:

```typescript
// Request
POST /api/forms/{form_id}/fields/reorder
{
  "ordered_ids": [123, 124, 125]
}

// Response: HTTP 204 No Content
```

---

### 3. Authentication Token Schema

**Contract ID**: `auth-token`

| Aspect | Backend | Frontend |
|--------|---------|----------|
| **File** | `backend/src/services/auth_service.py`, `backend/src/dependencies.py` | `frontend/src/composables/useApi.js`, `frontend/src/App.vue`, `frontend/src/components/LoginView.vue` |
| **Purpose** | JWT generation/validation and protected-response refresh | Token storage, API attachment, 401 shell reset |

**Token Payload**:

```python
# Backend JWT payload
{
    "sub": "1",            # User ID as string
    "username": "DECADE",  # Username snapshot
    "ver": 5,               # auth_version snapshot
    "exp": 1779265459       # Expiration timestamp
}
```

**Contract Rules**:
1. Frontend stores the access token in `localStorage['crf_token']`
2. Frontend attaches the token as `Authorization: Bearer <token>` via `getAuthHeaders()`
3. Backend validates `sub → user.id`、`username` and `ver → user.auth_version` in `get_current_user()`
4. Every `useApi.js` request captures the token it was sent with (read in the same step that builds its `Authorization` header, so the captured value is exactly what was sent; a request sent without a token captures `null`). On a 401 whose captured token still equals `localStorage['crf_token']` when the response arrives, `useApi.js` removes `crf_token` and dispatches `crf:auth-expired`; `App.vue` clears session shell state. A late 401 from a superseded session (logged out, or another user / another tab logged in) must NOT remove the newer token nor dispatch the event — the request itself still rejects as usual
5. Successful protected responses may carry `X-Refreshed-Token`; `useApi.js` must overwrite `localStorage['crf_token']` only if the response's captured token still equals the current `localStorage['crf_token']`. A late response from a superseded session must not resurrect or replace the newer token. A `cachedGet` caller that joins an in-flight request (dedup hit) is governed by that request's captured token. Requests that bypass `useApi.js` — such as the Word export download, project Logo, screenshot pages, `el-upload` actions, and login — do not process `X-Refreshed-Token` or dispatch the global `crf:auth-expired` event for a 401; this gap is accepted. Login intentionally stores its successful `access_token` and handles login failures separately
6. Password change or admin password reset still invalidates old tokens by incrementing `auth_version`
7. Frontend MAY decode JWT payload `exp` for display purposes; this decode MUST NOT be treated as authoritative — backend `get_current_user` remains the only authority for token validity.
8. Frontend MAY trigger `GET /api/auth/me` solely to request a fresh `X-Refreshed-Token`; this MUST NOT bypass the standard rate-limit or 401 handling.

**Validation**:
- Backend: `backend/tests/test_auth.py`
- Frontend: `frontend/tests/appSettingsShell.test.js`
- Frontend session-scoped write-back (rules 4–5): `frontend/tests/useApiSessionRace.test.js`

---

### 4. Word Import Screenshot Evidence Preview

**Contract ID**: `docx-screenshot-evidence`

| Aspect | Backend | Frontend |
|--------|---------|----------|
| **File** | `backend/src/routers/import_docx.py`, `backend/src/services/docx_screenshot_service.py` | `frontend/src/components/WordImportDialog.vue` (wizard + async `DocxCompareDialog` mount), `frontend/src/components/DocxCompareDialog.vue`, `frontend/src/components/DocxScreenshotPanel.vue`, `frontend/src/composables/useWordImport.js` (upload / deterministic execute state machine) |
| **Purpose** | Start screenshot job, expose status/page payload, fail fast on unsupported runtime | Show left evidence panel, poll status, and react to field clicks |

**Status Payload**:

```json
{
  "status": "starting | running | done | failed",
  "page_count": 0,
  "error": null,
  "page_ranges": {},
  "field_pages": {}
}
```

**Contracts**:
1. `DocxCompareDialog.vue` must render the left screenshot panel together with the right CRF preview panel
2. `DocxScreenshotPanel.vue` starts `/screenshots/start` and polls `/screenshots/status`
3. Field click uses `field_pages[currentFormName][field.index]` as the primary evidence locator
4. If a field has no concrete page mapping, frontend shows a gentle `未定位到原文页` hint and must not force-jump to the form's first page
5. On unsupported runtime (missing `pythoncom` / no Windows Word COM, or missing LibreOffice on Linux/macOS), backend task status must transition to `failed` with a user-visible Chinese error message instead of remaining stuck at `starting`. The auto-mode no-backend message is platform-aware (`_no_backend_message`): non-Windows names LibreOffice and never suggests the Word backend; Windows keeps the original text. Both variants start with 「无可用的文档渲染后端」. Startup runs a non-blocking self-check (`DocxScreenshotService.log_render_backend_status` from `main.py` lifespan): WARNING with an install hint when missing, INFO with the selected backend when ready.
6. Temp-id format and ownership: `temp_id` is a 32-lowercase-hex string minted on upload (`TEMP_ID_PATTERN = ^[0-9a-f]{32}$` in `docx_import_service.py`). The stored filename encodes the upload owner: `{temp_id}_u{user_id}_p{project_id}_{original}.docx`. Every temp-id surface (the `execute` request body plus the three screenshot `{temp_id}` path routes) validates the pattern and returns 422 on a malformed id. A temp id may only be used by the uploading user inside the uploading project.
7. Existence non-disclosure: a foreign id (another user's, or the same user's other project) MUST be answered byte-identically to a nonexistent id — the project convention of 403 for foreign projects is deliberately NOT followed here, because upload ids are 128-bit unguessable values and confirming existence would leak information. A frontend client therefore never needs to distinguish these cases.
8. Upload expiry: uploads older than 24 h (`UPLOAD_TTL_HOURS`) are purged together with their screenshot cache by an in-process sweep (`background_jobs.py`: once at startup, then hourly; disabled with `CRF_DISABLE_BACKGROUND_JOBS`). Legacy pre-fix filenames (12-hex ids) are un-attributable and are file-unlinked only.

**Validation**:
- Backend: `backend/tests/test_docx_screenshot_service.py`, `backend/tests/test_docx_temp_isolation.py`
- Frontend: `frontend/tests/docxBimodalPreview.test.js`
- Browser/manual: open Word import preview and confirm the dialog contains both `原始文档截图` and `导入效果`

#### 1. Scope / Trigger
- Trigger: any change to `backend/src/services/docx_screenshot_service.py`, `/screenshots/start|status|pages` route behavior, form-page detection, field-page evidence mapping, or screenshot-panel polling/cache semantics.
- Trigger: any bug fix where compact index / TOC pages are misclassified as content pages, or repeated panel opens recompute `page_ranges` without form-name changes.

#### 2. Signatures
```python
class ScreenshotStartRequest(BaseModel):
    form_names: List[str] = []
    forms_data: Optional[List[dict]] = None  # full parsed forms including field list

class ScreenshotStartResponse(BaseModel):
    status: str

class ScreenshotStatusResponse(BaseModel):
    status: str  # idle | starting | running | done | failed
    page_count: int = 0
    error: Optional[str] = None
    page_ranges: dict = {}   # {form_name: [start_page, end_page]}
    field_pages: dict = {}   # {form_name: {field_index: page}}
```
- `POST /projects/{project_id}/import-docx/{temp_id}/screenshots/start`
- `GET /projects/{project_id}/import-docx/{temp_id}/screenshots/status`
- `GET /projects/{project_id}/import-docx/{temp_id}/screenshots/pages/{page}`

#### 3. Contracts
- Form-page detection MUST prefer the LibreOffice-rendered PDF outline (`doc.get_toc()`), strip numeric heading prefixes like `1.` / `7.1.` before matching form names, and only fall back to text matching for unresolved forms.
- TOC/index-page detection MUST be driven by independent matched-form count and/or ratio over the full form-name set; it MUST NOT short-circuit on "short page text" alone.
- `page_ranges` caching is process-local and keyed by the sorted form-name signature. Reopening the screenshot panel with the same signature MUST reuse the last ranges/field-pages instead of rerunning detection.
- `field_pages[currentFormName][field.index]` remains the primary frontend evidence locator; `page_ranges[currentFormName]` is the form-level fallback/navigation context.
- Unsupported runtime or render failure still reports `status=failed` with a Chinese user-visible error; the page-detection/cache changes do not weaken this fail-fast contract.

#### 4. Validation & Error Matrix
| Condition | Expected behavior |
|---|---|
| PDF outline contains matching form headings | Use outline page as authoritative `start_page` |
| Outline exists but some forms do not match after prefix stripping | Only unresolved forms fall back to text matching |
| Compact index page contains many form names but short text | Must still be classified as TOC/index and skipped as content |
| Reopen screenshot panel with identical sorted form-name signature | `start()` returns cached task and MUST NOT rerun page detection |
| Reopen screenshot panel with changed sorted form-name signature | `start()` refreshes `page_ranges` / `field_pages` once |
| No screenshot backend / render failure | Status transitions to `failed` with a Chinese error message; non-Windows auto mode names LibreOffice (never the Word backend), and startup logged a WARNING with install guidance |
| Field has no concrete page mapping | Frontend shows `未定位到原文页` and MUST NOT force-jump |
| Malformed temp id (execute body or any `{temp_id}` path) | 422 via Pydantic/FastAPI pattern validation; frontend never sends one (it echoes the server-minted id) |
| Foreign temp id (not the caller's own upload in this project) | Byte-identical to a missing id: `execute` 400 「临时文件已过期，请重新上传」; `screenshots/start` 400 「临时文件不存在，请重新上传」; `screenshots/status` 200 `idle`; `screenshots/pages/{n}` 404 「截图不存在或尚未生成」 |
| Upload older than 24 h | Hourly sweep removes the file and its screenshot cache dir; in-flight clients then see the same missing-id responses |

#### 5. Good / Base / Bad Cases
- **Good**: outline has `1. 知情同意 -> p7`, `2. 访视日期 -> p8`; `page_ranges` starts at 7/8 even if pages 4-6 are compact index pages.
- **Base**: outline is empty, but text pages still locate forms by first non-index occurrence using the ratio-based TOC heuristic.
- **Bad**: a rule like `if len(text) < 400: return False` causes pages with 11-14 matched form names to be treated as content and collapses early forms onto pages 4-6.

#### 6. Tests Required
- Backend pure-function tests MUST cover:
  - compact index page -> `is_toc_page == True`
  - long content page with only 2 cross references -> `is_toc_page == False`
  - substring collision (`体重` vs `身高体重`) -> short name not counted independently
  - outline mapping -> true start pages come from outline, not first text hit
  - signature cache reuse -> unchanged signature skips redetection; changed signature refreshes once
- Backend integration test SHOULD be LibreOffice-gated on the real fixture `image/标准eCRF.docx`, asserting no form starts on pages 2-6 and `知情同意` resolves to the real content page.
- Frontend contract tests MUST keep polling/jump semantics unchanged (`frontend/tests/docxBimodalPreview.test.js`).

#### 7. Wrong vs Correct
**Wrong**
```python
if len(text) < 400:
    return False
```
Short compact index pages become false negatives, so many forms map to index pages.

**Correct**
```python
if hit_count >= 5 or (hit_count >= 2 and total_count > 0 and hit_count / total_count >= 0.4):
    return True
if 2 <= hit_count <= 4:
    return len(text) < 500
```
Decide TOC/index status from independent matched-form density, using length only as a gray-zone tiebreaker.

#### Deterministic Word Import and Retired AI Writes

##### 1. Scope / Trigger
- Trigger: Word preview/execute DTOs, import state/preview rendering, global template settings, or compatibility with old AI-review callers. This retirement does not remove weekly-release AI or Agent access/MCP.

##### 2. Signatures
- `POST /api/projects/{project_id}/import-docx/preview` returns `{forms, temp_id}`; forms retain parsed field metadata and no `ai_suggestions`. No `ai_task_id` / `ai_error` is returned.
- `DocxExecuteRequest`: `temp_id` (32-lowercase-hex), `form_indices: List[int]`; `DocxImportService.import_forms(target_project_id, file_path, form_indices)` applies only deterministic parsing.
- Admin-only `GET /api/settings` / `PUT /api/settings` read/save `{template_path}`; the update retains path-whitelist validation.
- `POST /api/settings/ai/test` and `GET .../import-docx/{temp_id}/ai-review/status` are removed routes (404), not compatibility shims.

##### 3. Contracts
- Reject presence of execute `ai_overrides` or the old settings keys `ai_enabled`, `ai_api_url`, `ai_api_key`, `ai_model`, `ai_api_format`, including null/empty values, with sanitized 422 and `AI 复核功能已移除，请刷新页面后重试`. No import/config write, upload consumption or submitted-value echo; authorization and unrelated unknown-field behavior remain unchanged.
- Wizard requests send `{temp_id, form_indices}` only. No review tasks, timers, acceptance state, AI renderer mode or override helper remains. Comparison retains screenshot evidence, deterministic `SimulatedCRFForm`, paper orientation and field-click evidence mapping; initial-open/reset/result/designer handoff stays intact.
- Runtime config no longer models AI settings. Legacy raw YAML `ai:` sections remain inert: do not expose them through settings or erase them during template-only updates. Preserve atomic unknown-key-retaining config updates and independent `RELEASE_AI_*`/`httpx` behavior; no database migration or rewrite of imported fields.

##### 4. Validation & Error Matrix

| Input / state | Expected |
| --- | --- |
| Valid owned deterministic upload/execute | Existing parsed fields, selected forms and result `detail[].form_id`; no AI metadata/calls |
| Legacy AI write key, even null/empty | 422 with fixed refresh guidance, no values echoed or mutation; a valid upload stays available |
| Settings request without required auth/admin role | Existing 401/403 behavior, including an old settings body from a non-admin |
| Removed AI route | 404 |
| Synthetic old YAML has `ai:` plus custom/auth sections | Runtime ignores AI; template-only save preserves unknown/custom sections without exposing them |

##### 5. Good / Base / Bad Cases
- **Good**: refreshed client uploads, compares screenshot/parsed fields and imports selected forms without AI parameters.
- **Base**: old stored YAML loads and unrelated configuration remains intact, without activating review.
- **Bad**: remove a DTO field and silently ignore stale `ai_overrides`; the caller believes field-type changes were applied when they were not.

##### 6. Tests Required
- `backend/tests/test_docx_import_contract.py`: no preview AI fields, stale execute input rejected before `import_forms`, no value echo/consumption/rows, null/empty rejection, deterministic log-row/choice persistence and result IDs.
- `backend/tests/test_permission_guards.py`: removed routes 404, settings template-only response/save, admin/auth/path guards and sanitized stale-settings rejection. `test_config.py`: inert legacy raw YAML survives template update.
- Frontend `docxBimodalPreview.test.js`, `component/WordImportDialog.spec.js`, `component/DocxCompareDialog.spec.js` and `component/AppSettingsBehavior.spec.js`: no AI UI/poll/payload, real deterministic preview, screenshot props/click mapping, normal wizard/settings lifecycle. Browser check: actual screenshot/effect panels, import/designer handoff and no AI network calls.

##### 7. Wrong vs Correct

```python
# Wrong: deleting only the declared field leaves Pydantic's extra-ignore behavior,
# so an old client may silently import different types than it expected.
class DocxExecuteRequest(BaseModel):
    temp_id: str
    form_indices: List[int]

# Correct: reject retired input at the actual request-model boundary; retain
# pattern/length validation on temp_id and never return the raw submitted body.
@model_validator(mode="before")
@classmethod
def reject_legacy_ai_overrides(cls, data: object) -> object:
    if isinstance(data, dict) and "ai_overrides" in data:
        raise HTTPException(422, "AI 复核功能已移除，请刷新页面后重试")
    return data
```

#### Managed Import Temporary Resources (temp-resource-lifecycle extension)

##### 1. Scope / Trigger
- Trigger: changes to streamed Word `.docx` preview uploads or project `.db` import uploads in `backend/src/routers/import_docx.py` and `backend/src/routers/projects.py`.
- Trigger: changes to `DocxImportService` temp naming / expiry, screenshot temp-directory placement, upload cancellation handling, or synchronous-heavy calls in async import routes.

##### 2. Signatures
```python
from pathlib import Path
from typing import Awaitable, Protocol, TypeVar

_T = TypeVar("_T")

class AsyncReader(Protocol):
    async def read(self, size: int = -1) -> bytes: ...

async def stream_upload_to_file(
    reader: AsyncReader,
    dest_path: Path,
    *,
    max_bytes: int,
    over_limit_message: str,
    magic_prefix: bytes | None = None,
    magic_message: str | None = None,
    chunk_size: int = 1024 * 1024,
) -> int: ...

async def await_with_drain(awaitable: Awaitable[_T]) -> _T: ...

DocxImportService.build_owned_filename(filename: str, *, user_id: int, project_id: int) -> tuple[str, str]
DocxImportService.build_owned_db_filename(*, user_id: int) -> tuple[str, str]
DocxImportService.purge_expired_uploads(*, max_age_hours: int = 24, now: float | None = None) -> int
```

Managed routes (the "six async routes" referenced below):
- `POST /api/projects/import/project-db` — Session-bearing: `run_in_threadpool` + `await_with_drain`
- `POST /api/projects/import/database-merge` — Session-bearing: `run_in_threadpool` + `await_with_drain`
- `POST /api/projects/import/auto` — Session-bearing: `run_in_threadpool` + `await_with_drain`
- `POST /api/projects/{project_id}/import-docx/preview` — `run_in_threadpool` for `parse_full` and screenshot start
- `POST /api/projects/{project_id}/import-docx/{temp_id}/screenshots/start` — `run_in_threadpool` for `parse_full` and screenshot start
- `POST /api/admin/cleanup-screenshots` — `run_in_threadpool` for `cleanup_old_caches`

##### 3. Contracts
- `DocxImportService.TEMP_DIR` and `DocxScreenshotService.BASE_DIR` MUST resolve to the same absolute `backend/uploads/docx_temp` directory via the leaf `temp_paths.py`; all callers MUST read the class attributes at call time so `backend/tests/conftest.py` can redirect them. `DOCX_TEMP_DIR` is referenced only by its definition and the two class-attribute assignments.
- Both `.docx` and project `.db` uploads MUST use `stream_upload_to_file`; the endpoint MUST NOT read the whole upload into a bytes object or duplicate the chunk loop.
- The writer MUST create the destination exclusively (`O_EXCL`) with mode `0600`, read/write in bounded chunks, reject before writing a chunk that exceeds `max_bytes`, and delete only its own partial file on any `BaseException`; cleanup failure is warning-only, MUST NOT replace the original exception, and the warning MUST NOT include the untrusted uploaded filename or raw exception text (newline-safe against log injection). SQLite magic validation uses the 15-byte prefix `b"SQLite format 3"` before checking size; a file hitting EOF before the full prefix simply fails the prefix check and is rejected with the same 400 (EOF-short compatible, no crash or hang), and validation MUST NOT require the trailing NUL byte. Chunk disk writes inside `stream_upload_to_file` MUST run via `run_in_threadpool` and be protected by `await_with_drain` (mirrors Starlette's spool write path).
- `.docx` stored names remain `{temp_id}_u{user_id}_p{project_id}_{sanitized_basename}.docx`. Project `.db` stored names MUST be `{temp_id}_u{user_id}_p0_upload.db`: the fixed stem and suffix do not include user-supplied filename text; `p0` means the destination project does not exist at upload time and is not an addressing API.
- Successful `.db` imports remove their temp file in the request `finally`; `purge_expired_uploads` also sweeps stale `.db` files — including SQLite sidecars `.db-wal` / `.db-shm` / `.db-journal` left by a hard kill — alongside `.docx` crash leftovers at the existing 24-hour TTL, and `cleanup_temp` globs cover `{temp_id}_*.db` plus the same sidecar suffixes so owned-id discard drops same-id `.db` artifacts too. The class-attribute path is the swept directory; do not create a second cleanup scheduler or a `.db` lookup-by-id endpoint. The removed full-read helper `DocxImportService.save_temp_file` MUST NOT be reintroduced.
- The Word preview endpoint MUST discard the saved upload on any failure after the file lands, including `CancelledError` raised at the threadpool `parse_full` / screenshot-start awaits (an outer `except BaseException: discard_upload(temp_id); raise` guard; the inner 400 mappings stay unchanged and discard is idempotent). `screenshots/start` MUST NOT discard — it creates no temp file and cancellation there must not remove an upload the client may still use.
- Synchronous-heavy calls in the six async routes MUST use `fastapi.concurrency.run_in_threadpool`. Calls sharing a request Session or an upload/file handle MUST additionally be wrapped in `await_with_drain`; its first cancellation is re-raised only after the worker completes, and worker errors during drain are logged without masking that cancellation. Do not substitute `asyncio.to_thread` for these calls.
- Multipart parsing and network transfer happen before the endpoint reads `UploadFile`; streaming only removes the endpoint-level whole-file RAM copy. It does not promise early network rejection or remove the framework spool-to-managed-file disk copy.

##### 4. Validation & Error Matrix
| Condition | Expected behavior |
|---|---|
| Project `.db` has an invalid / EOF-short magic prefix | HTTP 400, `文件不是有效的 SQLite 数据库`; remove partial file |
| Valid SQLite bytes exceed `_MAX_IMPORT_SIZE` | HTTP 400 with existing size-limit text; stop reading further chunks and remove partial file |
| `.docx` extension is absent / invalid | HTTP 400, `请上传 .docx 格式的Word文件`; no temp file |
| `.docx` stream exceeds `MAX_FILE_SIZE` | HTTP 400 with existing 10 MB limit text; remove partial file |
| Destination already exists or is a symlink | Exclusive create fails; preserve the pre-existing target |
| Read/write raises or caller is cancelled during a chunk | Close and remove only this call's partial file, then propagate the original failure |
| Request cancellation arrives while a Session/file-sharing worker runs | Drain until that worker finishes, then re-raise the first cancellation; dependency teardown does not overlap the worker |
| Request cancellation arrives during preview post-save processing (parse / screenshot start) | Saved upload discarded, cancellation propagates unchanged |
| Stale owned `.db` / `.docx` upload is older than 24 h | Existing sweep removes the file; owned Word uploads also drop screenshot cache |
| Hard kill leaves `.db-wal` / `.db-shm` / `.db-journal` sidecars | Sweep's suffix filter and `cleanup_temp` globs cover the sidecar suffixes: owned ids purged whole, legacy ids file-only |

##### 5. Good / Base / Bad Cases
- **Good**: a long or unusual uploaded `.db` filename is accepted, stored as a fixed owned `.db` name, imported, and removed in the request `finally`.
- **Base**: a valid upload below the cap is copied in bounded reads and written chunk-by-chunk; SQLite magic error precedence remains unchanged.
- **Bad**: `content = await file.read()` buffers the whole spool into application memory, `open(path, "wb")` overwrites a pre-existing path / uses permissive defaults, or a raw `Task.cancel()` lets request teardown race a worker using the same Session or file handle.

##### 6. Tests Required
- `backend/tests/test_streaming_db_upload.py` MUST cover magic-before-size including EOF-short input, cap enforcement on the already-read header, chunk-count / early-stop behavior, exact errors, partial-file cleanup, cleanup-warning privacy, exclusive-create preservation, `0600` permissions, fixed owned filename, and successful import.
- `backend/tests/test_streaming_docx_upload.py` MUST cover size rejection / early stop / cancellation cleanup, preview cancellation discarding the saved upload (`test_cancelled_parse_discards_saved_docx_upload`), and normal upload preview.
- `backend/tests/test_temp_dir_single_source.py` MUST assert defaults are equal, absolute, cwd-independent, and end in the `uploads/docx_temp` path (platform-agnostic parts comparison) in a subprocess without the pytest fixture redirect.
- `backend/tests/test_docx_temp_isolation.py` MUST cover `.db` expiry, fresh-file retention, legacy-file cleanup, `cleanup_temp` covering `{temp_id}_*.db`, SQLite sidecar purge (`test_should_purge_expired_owned_db_upload_with_sidecar_files` / `test_should_purge_expired_legacy_db_sidecar_file_only`), and associated owned-artifact cleanup (including newline-filename regressions proving cleanup/sweep failure warnings never log the untrusted basename).
- `backend/tests/test_async_heavy_threadpool.py` MUST spy on `fastapi.concurrency.run_in_threadpool` for each of the six heavy async endpoints and assert the three Session-bearing routes call `await_with_drain`.
- `backend/tests/test_await_drain.py` MUST cover successful work, worker errors with and without cancellation, repeated raw cancellation, inner cancellation, AnyIO-scope cancellation during drain, and worker completion before request teardown.

##### 7. Wrong vs Correct
**Wrong**
```python
content = await file.read()
path.write_bytes(content)
```
This creates a second whole-file RAM copy and does not provide shared partial-file cleanup / exclusive creation.

**Correct**
```python
await stream_upload_to_file(
    file,
    dest,
    max_bytes=MAX_BYTES,
    over_limit_message=OVER_LIMIT_MESSAGE,
    magic_prefix=b"SQLite format 3",
    magic_message="文件不是有效的 SQLite 数据库",
)
```
The shared writer applies bounded reads, magic-before-size validation, exclusive private creation, and cleanup on every failure; callers retain their existing response mapping and request `finally` cleanup.

---

### 5. Word Preview / Export Strict Table-Field Parity

**Contract ID**: `preview-export-parity`

| Aspect | Backend (Word export) | Frontend (Word preview) |
|--------|----------------------|-------------------------|
| **Files** | `backend/src/services/export_service.py`, `backend/src/services/width_planning.py`, `backend/src/services/word_table_parity.py`, `backend/scripts/compare_word_table_parity.py` | `frontend/src/composables/useCRFRenderer.js`, `frontend/src/composables/formFieldPresentation.js`, `frontend/src/components/FormDesignerTab.vue` (designer state/cache/persistence owner), `frontend/src/components/DesignerWordPreview.vue` (shared designer `word-page` preview markup, rendered twice with `scope="main"` / `scope="designer"`), `frontend/src/components/VisitFormPreviewDialog.vue` (self-contained visits preview dialog; owns the visit preview table markup since the `visits-preview-split` extraction 2026-10-12 — its parent `VisitsTab.vue` is only the open/close bridge), `frontend/src/components/TemplatePreviewDialog.vue`, `frontend/src/styles/main.css` |
| **Purpose** | Render the authoritative `.docx` and expose a strict comparator for exported table fields | Render on-screen table fields with the same form/table/row/cell text model |
| **Shared Constants** | `FILL_LINE_WEIGHT = 6`, width-aware fill-line length for text controls (`compute_fill_line_char_count` / `computeFillLineCharCount`: `UNDERSCORE_CHAR_CM=0.19`, `CELL_HPAD_CM=0.4`, `FILL_LINE_SAFETY_CM=0.2`, min **6** / max **20** — user-set cap 2026-09-30, ≈20×0.19=3.8cm), legacy fixed fill-line length **16** for whole-cell no-width callers, page font **SimSun 10.5pt**, label font-size tiers `default=10.5pt`, `large=12pt`, `small=9pt`, table-cell vertical rhythm **5.25pt / 1.0**, vertical-choice inter-option gap `VERTICAL_OPTION_GAP_PT = 3` | Same text constants; the auto-generated (first) fill-line span emitted by `renderCtrlHtml` additionally carries an inline `max-width:10.0em` (= `FILL_LINE_MAX_CHARS × 0.5`) so `.word-page` flex-fill cannot stretch it past the 20-character equivalent — direct `toHtml` user-authored underscores (default values, unit suffixes) stay uncapped; label font-size tiers map to preview pixels `default=CSS default`, `large=16px`, `small=11px`; vertical gap mirrored by `.choice-group--vertical .choice-atom + .choice-atom { margin-top: 3pt }` |

**Scope / Trigger**: any change to Word preview or Word export table-field text, choice options, fill-lines, numeric/date placeholders, inline grouping, form section pagination, or strict parity extraction.

**Strict comparator signatures**:

```python
@dataclass(frozen=True)
class TableFieldForm:
    name: str
    tables: list[list[list[str]]]

def extract_docx_form_table_fields(docx_path: Path) -> list[TableFieldForm]: ...
def compare_table_field_forms(preview_forms, export_forms, max_mismatches=50) -> TableFieldParityReport: ...
```

**Contracts**:

| Rule | Preview | Export | Required behavior |
|------|---------|--------|-------------------|
| Choice marker-label spacing | `○其他`, `□选项1` | same literal text in DOCX runs | No internal space between marker and label. Export forces every DOCX run containing `○`/`□` to SimSun in `_set_run_font` (ascii+hAnsi), so markers render SimSun even when re-colored via `text_color` (color-only `_set_run_font` calls skip the font reset) or when they originate from literal default-value text; preview relies on CSS `font-family: SimSun`. |
| Choice option separator | horizontal choices join with two ASCII spaces | same | The two spaces separate options, not marker and label. |
| Vertical choice option gap | `.choice-group--vertical` blocks with `margin-top: 3pt` between atoms; renderer joins with empty separator (no `<br>`) | each option is its own paragraph; non-first paragraph `space_before = Pt(VERTICAL_OPTION_GAP_PT)` (=3), first stays `Pt(0)`, `line_spacing = 1.0` | Inter-option gap value (3pt) must stay identical on both sides; font 10.5pt + line 1.0 already aligned. |
| Default text fill-line (normal table) | `renderCtrl(field, computeFillLineCharCount(controlFrac * availableCm))` | `_render_field_control(field_def, fill_line_chars=compute_fill_line_char_count(widths[1]))` | Underscore count is derived from the **control column width (cm)** via the shared estimator so it fills the column without wrapping. Both stacks MUST use identical constants `UNDERSCORE_CHAR_CM=0.19`, `CELL_HPAD_CM=0.4`, `FILL_LINE_SAFETY_CM=0.2`, `FILL_LINE_MIN_CHARS=6`, `FILL_LINE_MAX_CHARS=20` (user-set cap 2026-09-30 — widths whose raw count exceeds 20 clamp to 20, e.g. the old `8.77 → 43` boundary now exports 20), `FILL_LINE_EPSILON=1e-9`, and the same `available_cm` per paper orientation (portrait 14.66 / landscape 23.36). **Rounding MUST be `floor(usable / UNDERSCORE_CHAR_CM + FILL_LINE_EPSILON)`** — backend uses `math.floor` (NOT Python float `//`, which diverges from JS `Math.floor` at boundaries below the cap, e.g. `3.83 → 16` vs `17`); the epsilon absorbs ULP-level differences in `fraction × available_cm` between stacks. The frontend `renderCtrlHtml` path additionally caps the **auto-generated leading** fill-line span's visual width at `max-width:10.0em` inline (HTML-only: preview JSON cell text and exported `.docx` text stay at the shared 20-underscore count; direct `toHtml` user-authored underscores are never capped). **`available_cm` for the normal table is 23.36 when EITHER `paper_orientation === 'landscape'` (legacy `force_landscape`) OR the form is `mixed_landscape`; else 14.66.** This mirrors backend exactly: `_classify_form_layout` returns `mixed_landscape` when `has_regular && has_inline && max_inline_block_width > 4 && paper_orientation !== 'portrait'`, and the `mixed_landscape` branch renders BOTH inline AND normal groups at `LANDSCAPE_CONTENT_WIDTH_CM` (so `_add_field_row` fill-lines use 23.36 even under `auto`). The shared frontend resolver is `visitPreviewLandscape.js#resolveNormalTableAvailableCm(renderGroups, paperOrientation)` (with `isMixedLandscape` + exported `AVAILABLE_CM_PORTRAIT/LANDSCAPE` constants — single source for all preview paths). All preview paths that render normal control cells MUST thread the count via this resolver over the WHOLE form's render groups: `FormDesignerTab.vue` (`renderGroups`/`designerRenderGroups` + `selectedFormPaperOrientation`), `VisitFormPreviewDialog.vue` (`previewRenderGroups` + `formPreviewPaperOrientation`, moved out of `VisitsTab.vue` in `visits-preview-split`), `TemplatePreviewDialog.vue` (`previewRenderGroups` + the template form's real `paper_orientation` — the `import-template/form-fields` API now returns it via `ImportService.get_template_form_paper_orientation`, with `'auto'` fallback for legacy templates missing the column), `SimulatedCRFForm.vue` (`paperOrientation` prop → `buildFormDesignerRenderGroups(displayFields)` → resolver; `availableCm` prop overrides; `DocxCompareDialog.vue` passes `paper-orientation`). |
| Default text fill-line (inline table whole-cell) | `renderCtrl(field, getInlineFillChars(fields)[col])` via `getInlineRows(fields, fillCharsByCol)` | `_render_field_control(field_def, fill_line_chars=compute_fill_line_char_count(col_widths[col_idx]))` in `_add_inline_table` | Each inline column's whole-cell text fill-line adapts to that column's planned cm width. Frontend per-column count = `planInlineColumnFractions(fields)[col] × resolveInlineTableAvailableCm(formGroups, group, paperOrientation)`; backend uses the column's actual `col_widths[col_idx]`. `resolveInlineTableAvailableCm` mirrors backend `_add_inline_table` available_cm: portrait→14.66, landscape→23.36, mixed_landscape→23.36, else per-group `>4 cols → 23.36 (needs_temporary_landscape) / ≤4 → 14.66`. Non-override case only; drag-overridden inline widths use planner fractions (minor gap). Only standalone inline groups; frontend unified-preview inline bands stay 16. |
| Default text fill-line (no-width helper call / frontend `unified` preview) | `________________` | `"_" * 16` | The backend whole-form unified renderer was deleted (task `export-layer-cleanup`); production export call sites all pass an explicit `fill_line_chars`, so the 16-underscore fallback now survives only for direct no-width helper calls (tests) and the empty-choice placeholder. The frontend `unified` preview remains structurally different from the separate inline+normal export. Empty-choice placeholder also stays here (preview renders default `○是 ○否`, export renders underscores — pre-existing divergence). |
| Numeric placeholder | repeated boxes such as `|__||__||__|.|__|` | same | Each digit uses a standalone `|__|` box. Absent/NULL `decimal_digits` renders as **0** fractional places, with no decimal separator; explicit `0..15` precision and the unit suffix are preserved. This is a rendering default, not a write-back or definition migration. |
| Datetime placeholder | date + two ASCII spaces + time | same | Date/time separator is exactly two spaces. |
| Inline default fallback | repeat full `renderCtrl(field)` when no scoped default exists | same exported control text | Do not collapse fallback controls to six underscores. |
| Inline scoped default | multiline defaults expand rows; missing later rows fall back to full control text | same row text model | Empty trailing default rows are trimmed before row expansion. |
| Group ordering | continuous normal/inline segments preserve `order_index` | `_group_form_fields` preserves the same segments | Never aggregate all normal fields before or after inline blocks. |
| Merged export cells | preview has one logical cell | comparator collapses duplicate `python-docx` merged-cell aliases by `cell._tc` identity | Row/cell denominators must count logical cells. |
| Structure-row shading | `getFormFieldStructurePreviewStyle()` applies default `#D9D9D9` only to log rows; label rows have no default fill; any custom `bg_color` renders as solid `#RRGGBB` with no alpha suffix | `_add_log_row()` uses `bg_color or 'D9D9D9'`; `_add_label_row()` adds no default shading (both share `_fill_structure_row_cell` with log-only styling; the unified export path that also shaded labels was deleted in `export-layer-cleanup`) | Preview must not append `40` alpha to structure-row colors; default gray applies only to log rows, never to labels. |
| Label font-size tiers | `LABEL_FONT_SIZE_PX = { large: '16px', small: '11px' }`; `default` writes no inline `font-size` and keeps the CSS baseline | `DEFAULT_LABEL_FONT_PT = 10.5`; `_LABEL_FONT_SIZE_PT = { 'large': 12.0, 'small': 9.0 }` | Changing any tier must update the counterpart mapping and the frontend/backend label-style tests together. |
| Form section pagination | preview form order matches export form order | portrait forms use next-page section breaks | Do not replace portrait section breaks with plain page breaks. |
| Title and table geometry | `.wp-form-title` left-aligned; `.word-page td` keeps 5.25pt / 1.0 rhythm | `python-docx` Heading-1 default left alignment and matching paragraph spacing | CSS geometry tests lock the visual baseline. |

**Numeric rendering signatures**: frontend `renderCtrl(field, fillLineChars = null) -> string`; backend `ExportService._render_field_control(field_def, fill_line_chars: int | None = None) -> str`. Normal and inline export dispatch share the latter; preview consumers share the former. Input/database types stay nullable.

**Good / Base / Bad Cases**:
- **Good**: numeric field with three integer digits, NULL decimal digits and unit `岁` → `|__||__||__| 岁` in both preview and Word; stored NULL stays NULL.
- **Base**: explicit two decimal digits → `|__||__||__|.|__||__| 岁`; explicit zero has no decimal separator; explicit maximum 15 remains supported.
- **Bad**: silently substitute two places for unset precision, rewrite stored definitions to zero, special-case the AGE field, or update only one renderer.

**Tests Required**: `backend/tests/test_export_service.py::test_export_numeric_precision_defaults_to_zero_without_mutating_definition` covers NULL/0/1/2/15 with units in normal and inline DOCX tables and verifies precision is unchanged. The `numeric precision ...` cases in `frontend/tests/columnWidthPlanning.test.js` cover omitted/NULL/0/1/2/15 in plain-text and HTML rendering with a frozen input. Run these alongside the existing parity matrix below.

**Validation & Error Matrix**:

| Change | Required validation |
|--------|---------------------|
| Choice markers/options/trailing fill-lines | Backend export tests, frontend renderer tests, strict comparator on real fixture |
| Vertical-choice inter-option gap | `backend/tests/test_export_unified.py::test_export_vertical_choice_options_have_inter_option_gap` (asserts first `space_before=0`, others `=VERTICAL_OPTION_GAP_PT`) and `frontend/tests/formFieldPresentation.test.js` vertical block/margin assertions |
| Numeric/date placeholder literals | Backend export tests and `frontend/tests/columnWidthPlanning.test.js` |
| Inline fallback/default row expansion | Component preview source tests plus strict comparator |
| Normal/inline grouping or ordering | `backend/tests/test_export_service.py` and preview grouping tests |
| Merged/log-row table extraction | `backend/tests/test_word_table_parity.py` |
| Structure/log-row shading | `frontend/tests/formFieldPresentation.test.js`, `backend/tests/test_export_unified.py::test_export_unified_preserves_cell_shading`, and manual A4 side-by-side preview vs exported `.docx` at 100% zoom |
| Label font-size tiers | `frontend/tests/formFieldPresentation.test.js` and backend export label-style tests that cover `resolve_label_font_pt` / rendered Word runs |
| Section break or Word geometry | `backend/tests/test_export_service.py`, `frontend/tests/wordPageGeometry.test.js`, manual A4 side-by-side if browser/Word is available |

**Synchronization Checklist**:
- [ ] Update `export_service.py` `_render_choice_field`, `field_rendering.get_option_labels`, `_group_form_fields`, and section-break logic when export behavior changes
- [ ] Update `useCRFRenderer.js` `renderCtrl` (plain text) and `renderCtrlHtml → renderChoiceHtml` (HTML) together
- [ ] Update all preview table paths: `FormDesignerTab.vue` (render data + state), `DesignerWordPreview.vue` (the shared table/markup actually rendering the cells), `VisitFormPreviewDialog.vue` (the visit preview table), and `TemplatePreviewDialog.vue`
- [ ] Keep structure-row shading aligned: `formFieldPresentation.js#getFormFieldStructurePreviewStyle()` must mirror `export_service.py` log-row/label-row defaults and use solid custom `bg_color` (no `40` alpha suffix)
- [ ] If changing planner weight, update both `FILL_LINE_WEIGHT` constants and width-planning tests
- [ ] If changing the width-adaptive fill-line, keep `compute_fill_line_char_count` (`width_planning.py`) and `computeFillLineCharCount` (`useCRFRenderer.js`) byte-for-byte equivalent, sync the underscore constants (cap is **20** since 2026-09-30), and run `backend/tests/test_fill_line_width.py` + the `9.3e/9.3f` cases in `frontend/tests/columnWidthPlanning.test.js`; if the `FILL_LINE_MAX_CHARS` cap changes, the `renderCtrlHtml`-only inline `max-width` (10× the cap in em) must change with it, direct `toHtml` calls stay uncapped, and `planner_cases.json` must be regenerated (fractions use `FILL_LINE_WEIGHT`, so no fixture diff is expected)
- [ ] If changing extraction semantics, update `word_table_parity.py` and comparator tests
- [ ] Run `backend/tests/test_export_unified.py`, `backend/tests/test_export_service.py`, `backend/tests/test_width_planning.py`, `backend/tests/test_word_table_parity.py`
- [ ] Run `frontend/tests/columnWidthPlanning.test.js`, `frontend/tests/wordPageGeometry.test.js`, `frontend/tests/formFieldPresentation.test.js`, `frontend/tests/designerPreviewSplit.test.js`, `frontend/tests/component/DesignerWordPreview.spec.js`, `frontend/tests/visitPreviewSplit.test.js`, `frontend/tests/component/VisitFormPreviewDialog.spec.js`
- [ ] For release evidence, run `backend/scripts/compare_word_table_parity.py` against preview JSON and exported `.docx`; expected strict evidence is 54/54 forms, 480/480 rows, 1181/1181 cells, mismatches 0 for the current fixture
- [ ] Manual: side-by-side A4 zoom 100% preview vs exported `.docx` at Word/WPS 100% zoom when GUI tools are available

**Wrong vs Correct**:

```python
# Wrong
atom_text = label + " " + trailing_fill

# Correct
trailing_fill = "_" * (fill_line_chars or 6)
atom_text = label + trailing_fill
```

```javascript
// Wrong
return options.map(option => `○ ${option.text}`).join('  ')

// Correct
return options.map(option => '○' + option.text).join('  ')
```

```javascript
// Wrong
return { lines: ['______'], repeat: true, fallback: '______' }

// Correct
const ctrl = toHtml(renderCtrl(formField.field_definition))
return { lines: [ctrl], repeat: true, fallback: ctrl }
```

```javascript
// Wrong: an unset precision silently becomes two decimal places.
const decimals = field.decimal_digits ?? 2

// Correct: rendering-only fallback; explicit precision and stored NULL survive.
const decimals = field.decimal_digits ?? 0
```

**Common Pitfall** (recorded incidents):
> Updating only `renderChoiceHtml` leaves the plain-text `renderCtrl → toHtml` path stale in Visits/designer inline previews.
> Updating only frontend literals leaves `width_planning.py` and exported `.docx` widths/text out of sync.
> Comparing `python-docx` `row.cells` directly overcounts merged cells unless duplicate `cell._tc` aliases are collapsed.

---

### 6. aCRF Annotation Geometry

**Contract ID**: `acrf-annotation-geometry`

| Aspect | Backend | Frontend |
|--------|---------|----------|
| **Files** | `backend/src/services/export_service.py`, `backend/src/schemas/form.py` | `frontend/src/composables/acrfAnnotationGeometry.js`, `frontend/src/composables/useAcrfAnnotationDrag.js`, `frontend/src/components/FormDesignerTab.vue` (annotation state, drag gate, persistence owner), `frontend/src/components/DesignerAcrfAnnotation.vue` (per-marker markup + styles; presentational, no target prop; since `visits-preview-split` 2026-10-12 the single owner of the annotation marker CSS — the VisitsTab copy was deleted), `frontend/src/components/DesignerWordPreview.vue` (designer annotation call sites), `frontend/src/components/VisitFormPreviewDialog.vue` (visits preview host: annotation call sites + own `useAcrfAnnotationDrag` instance, mounted by the bridge-only `VisitsTab.vue`), `frontend/src/composables/useVisitPreviewAnnotation.js` (visits-side annotation glue: target construction, styles, drag gate, flush/dispose) |
| **Purpose** | Persist validated annotation offsets and convert them into Word floating-box `posOffset` values | Render the same aCRF annotation geometry in browser preview and persist vertical drag offsets back to `Form.annotation_positions` |

**Storage schema**:

```json
{
  "_form": { "y": -18 },
  "LBTESTCD": { "y": 25 }
}
```

- `annotation_positions` lives on the **Form** record as JSON / JSON-string content.
- The reserved key `_form` stores the form `domain` annotation offset.
- Every field annotation key is the field definition `variable_name`.
- Each value stores a single vertical offset `y`; Phase 1 does **not** persist horizontal movement.

**Units and clamp**:

```python
# backend/src/schemas/form.py / export_service.py
offset_y_01cm: int                     # signed integer in 0.01cm units
ANNOTATION_POSITION_MIN_Y = -200       # -2.00cm
ANNOTATION_POSITION_MAX_Y = 200        # +2.00cm
```

```javascript
// frontend/src/composables/acrfAnnotationGeometry.js
export const ANNOTATION_POSITION_MIN_Y = -200
export const ANNOTATION_POSITION_MAX_Y = 200
export const ACRF_ANNOTATION_EMU_PER_01CM = 3600
```

- `offset_y` MUST be a finite integer in **0.01cm** units.
- Backend schema validation and backend export both clamp to `[-200, 200]`.
- Frontend drag conversion must round to the nearest integer `0.01cm` unit before PATCH.

**Geometry / sign contract**:

```text
1in = 914400 EMU = 96 CSS px = 72 pt
1cm = 360000 EMU
0.01cm = 3600 EMU
defaultVerticalOffset = -26940 EMU
posOffset = defaultVerticalOffset + deltaY01cm * 3600
+deltaY means moving the annotation downward
```

- Default vertical offset centers the `0.7cm` box on the cell's single text line: `-(Cm(0.7)=252000 - Pt(15.6)=198120)/2 = -26940 EMU` (updated 2026-07-14 from the previous `-120000`; no migration of stored `annotation_positions.y` — already-customized offsets shift with the new baseline).

- The export-side `wp:positionV/@posOffset` MUST use `default + Δy`, not `default - Δy`.
- The preview-side `top` CSS value MUST derive from the same formula after EMU→cm conversion.
- Frontend drag math uses the CSS absolute-unit identity `96 px = 1in`; do not replace it with device-pixel or zoom-dependent heuristics.

**Shared frontend/backend constants**:

- Visual constants that must evolve together: font size `8pt`, box height `0.7cm`, X padding `22860 EMU`, Y padding `18000 EMU`, border width `12700 EMU`, max width `4.6cm`, default vertical offset `-26940 EMU`, background fill opacity `0.25` (`ACRF_ANNOTATION_BACKGROUND_OPACITY`; Word writes `<a:alpha val="25000"/>` — opacity × 100000 — beneath the annotation shape fill color only; annotation text and border, and the reset control's own state opacities, stay unchanged).
- Frontend single source: `frontend/src/composables/acrfAnnotationGeometry.js`
- Backend single source: `backend/src/services/export_service.py`
- Validation/storage single source: `backend/src/schemas/form.py`

**Preview / export parity note**:

- Export annotations are floating text boxes (`w:drawing` / `wp:anchor`) and must not enter strict table text.
- `backend/src/services/word_table_parity.py` extracts only `Table.cell.text`; floating annotation text therefore stays outside strict table-field parity.
- Any preview JSON extractor used with `backend/scripts/compare_word_table_parity.py` MUST ignore `.wp-acrf-annotation` descendants and compare only the form / row / cell table text model.

**Synchronization Checklist**:
- [ ] Update `export_service.py` annotation constants and `posOffset` math together
- [ ] Update `schemas/form.py` validation when changing key semantics or clamp limits
- [ ] Update `acrfAnnotationGeometry.js` constants, unit conversions, and `resolveAnnotationTopCm`
- [ ] Keep `FormDesignerTab.vue` (drag gate, target resolution, PATCH) and `VisitFormPreviewDialog.vue` + `useVisitPreviewAnnotation.js` (visits-side drag gate, target resolution, PATCH — extracted from `VisitsTab.vue` in `visits-preview-split`) on the same `annotation_positions` storage shape and drag gate rules; `DesignerAcrfAnnotation.vue` stays presentational and never computes offsets, and is the single owner of the annotation marker CSS (do not re-add a copy in a host component)
- [ ] Run `backend/tests/test_export_acrf.py`, `backend/tests/test_export_service.py`, `backend/tests/test_export_unified.py`, `backend/tests/test_word_table_parity.py`
- [ ] Run `backend/tests/test_acrf_offset_consistency.py`: the frontend-exported `ACRF_ANNOTATION_DEFAULT_VERTICAL_OFFSET_EMU` must equal the backend constant; changing either side alone must fail this test.
- [ ] Run `frontend/tests/acrfAnnotationGeometry.test.js`, `frontend/tests/acrfAnnotationPersistence.test.js`, `frontend/tests/acrfViewToggle.test.js`, `frontend/tests/component/DesignerAcrfAnnotation.spec.js`, `frontend/tests/visitPreviewSplit.test.js`, `frontend/tests/component/VisitFormPreviewDialog.spec.js`

---

### 9. API Base Path (Subpath Deployment)

**Contract ID**: `api-base-path`

| Aspect | Backend | Frontend |
|--------|---------|----------|
| **Files** | `backend/main.py` (zero-aware — only `/`, `/assets/*`, `/api/*`) | `frontend/vite.config.js`, `frontend/src/composables/useApi.js`, `frontend/src/App.vue`, `frontend/src/components/WordImportDialog.vue`, `frontend/src/components/LoginView.vue`, `frontend/src/components/ProjectInfoTab.vue`, `frontend/src/components/DocxScreenshotPanel.vue` |
| **Purpose** | Serve the app at a subpath (e.g. `/crf/`) without backend changes | Prefix all asset and API requests with the deploy base at build time / fetch boundary |

**Contract Rules**:

1. **Build**: `frontend/vite.config.js` reads `VITE_BASE_PATH` (default `/`) and normalizes it into `base` (`/crf` → `/crf/`). Lazy-loaded chunk URLs are baked from `base` at build time; default builds stay root-relative so the desktop package (`backend/crf.spec` snapshots `frontend/dist`) keeps working.
2. **Runtime prefix**: `useApi.js` exports `apiUrl(path)` and applies the prefix **only at the 6 `fetch()` boundaries** (`get` / `cachedGet` / `post` / `put` / `patch` / `del`). Cache keys, `_pending`, `invalidateCache(prefix)` and `_autoInvalidate` keep the **raw `/api/...` paths** — never prefix the cache layer.
3. **Bypass sites**: any code that bypasses `useApi.js` (bare `fetch('/api/...')`, `el-upload :action`, blob-download helpers) must wrap with `apiUrl(...)`. The current inventory is **ten** call sites across six components (`ProjectInfoTab.vue` 2, `App.vue` 3, `OrganizationManagementView.vue` 2, and `LoginView.vue` / `WordImportDialog.vue` / `DocxScreenshotPanel.vue` 1 each) — counted per call site, not per component; the `useApi.js` internals are not bypass sites. Sites: `LoginView.vue` (login fetch); `App.vue` (Word export fetch, `_blobDownload`, `import/auto` fetch); `WordImportDialog.vue` (Word import upload `:action` — this upload boundary moved out of the App shell with the Word-import wizard extraction, task `app-word-import-split`, 2026-10-11); `ProjectInfoTab.vue` (project-logo GET, org-preset logo GET — profile multipart PUT now uses the existing useApi PUT boundary); `OrganizationManagementView.vue` (org-preset logo GET + PUT); `DocxScreenshotPanel.vue` (`pageUrl`). Guarded by `frontend/tests/basePathDeployment.test.js`, whose recursive scan covers every `src/**/*.{vue,js}` file. The Quick Reference includes both OrganizationManagementView sites; its former nine-site mirror omitted those two and was not a separate inventory.
4. **Reverse proxy**: nginx must strip the prefix before reaching the backend — `location /crf/ { proxy_pass http://127.0.0.1:8888/; }` (the trailing slash is required) plus `location = /crf { return 301 /crf/; }`. See `deploy/nginx/crf-editor.conf.example`.
5. **Dev proxy**: `server.proxy` in `vite.config.js` follows the base (`/api` vs `/crf/api` + `rewrite`), so both modes work in `npm run dev`.
6. **Desktop**: packaging must use a default root-path build; subpath builds are opt-in and documented in README (中/EN).

---

### 7. Form Paper Orientation

**Contract ID**: `form-paper-orientation`

| Aspect | Backend | Frontend |
|--------|---------|----------|
| **Files** | `backend/src/models/form.py`, `backend/src/schemas/form.py`, `backend/src/database.py`, `backend/src/routers/forms.py`, `backend/src/services/project_clone_service.py`, `backend/src/services/project_import_service.py`, `backend/src/services/export_service.py` | `frontend/src/components/FormDesignerTab.vue`, `frontend/src/components/VisitFormPreviewDialog.vue` (its `VisitsTab.vue` parent is only the open/close bridge since `visits-preview-split`) |
| **Purpose** | Persist per-form `paper_orientation`; honor it in Word export | Edit per-form orientation; render designer & visit preview with correct A4 geometry |

**Schema**:

```python
# Backend (models/form.py + schemas/form.py)
paper_orientation: Literal["auto", "landscape", "portrait"] = "auto"
```

- Lightweight migration in `backend/src/database.py` adds the column to legacy DBs with default `"auto"`.
- `project_clone_service.py` and `project_import_service.py` preserve / default the field when copying or importing old `.db` files.
- `export_service.py` consults the value to decide A4 landscape vs portrait per form section.

**Frontend resolution**:

```javascript
// FormDesignerTab.vue  /  VisitFormPreviewDialog.vue (visit preview; parent VisitsTab.vue is the bridge only)
const landscapeMode = resolveLandscape(form.paper_orientation, autoFallbackFlag)
// 'auto'      → fall back to content-driven decision
// 'landscape' → force landscape
// 'portrait'  → force portrait
```

- Designer: `selectedFormPaperOrientation` + `resolveLandscape` drive `.designer-scaled-word-page.landscape`.
- Visits preview: `VisitFormPreviewDialog.vue`'s `resolvePreviewLandscape` + `previewLandscapeMode` drive the same CSS class on inline preview.
- Both previews share a **fixed A4 page geometry** (21cm×29.7cm, landscape flips to 29.7cm×21cm): the designer preview uses `.designer-scaled-word-page` and the visits preview uses the shared global `.word-page--a4` (`frontend/src/styles/main.css`, 2026-07-14; the markup moved from `VisitsTab.vue` to `VisitFormPreviewDialog.vue` in `visits-preview-split`). Keeping the same fixed A4 on both sides is what makes their aCRF field-annotation vertical positions match (same `td.row-resize-anchor` positioned ancestor + same wrapping/row heights); do not revert the visits preview (`VisitFormPreviewDialog.vue`, moved out of `VisitsTab.vue` in `visits-preview-split`) to the elastic `max-width` page.
- Legacy `localStorage['crf_forceLandscape']` is migrated **once** to per-form settings on first load; do not reintroduce reads of the legacy global flag after migration.

**Contract Rules**:
1. The string set is closed: only `"auto" | "landscape" | "portrait"`. Adding a new value requires schema + migration + both UI sites + export.
2. Export decision MUST match the frontend `resolveLandscape` semantics for the same value; do not diverge "auto" behavior between preview and export.
3. CSS class is `.word-page.landscape` / `.designer-scaled-word-page.landscape` (see `frontend/src/styles/main.css` and `wordPageGeometry.test.js`). Renaming the class breaks the geometry contract.
4. Project clone / Word-`.docx` import / legacy `.db` import paths must preserve or default the field, never drop it.

**Synchronization Checklist**:
- [ ] Update `Form` model column + Pydantic schema
- [ ] Extend `database.py` lightweight migration for the new value (if expanding the enum)
- [ ] Update `forms.py` create/update routes
- [ ] Update `project_clone_service.py` & `project_import_service.py` field carry-over
- [ ] Update `export_service.py` orientation branch
- [ ] Update `FormDesignerTab.vue` (`selectedFormPaperOrientation`, `resolveLandscape`, edit radio-group)
- [ ] Update `VisitFormPreviewDialog.vue` (`resolvePreviewLandscape`, `previewLandscapeMode`) — moved out of `VisitsTab.vue` in `visits-preview-split`
- [ ] Run `backend/tests/test_form_paper_orientation.py`, `test_export_paper_orientation.py`, `test_project_copy.py`
- [ ] Run `frontend/tests/visitPreviewLandscape.test.js`, `wordPageGeometry.test.js`

---

### 8. Checkbox Field Type

**Contract ID**: `checkbox-field-type`

| Aspect | Backend | Frontend |
|--------|---------|----------|
| **Files** | `models/field_definition.py`, `schemas/field.py`, `services/field_rendering.py`, `services/export_service.py`, clone/import services | `useCRFRenderer.js`, `formDesignerPropertyEditor.js`, field/designer/preview components |
| **Purpose** | Persist and export a codelist-free single checkbox control | Edit and render the same virtual single checkbox control |

#### 1. Scope / Trigger

- Trigger: changing `field_type="复选"`, `checkbox_label`, checkbox rendering, default-value eligibility, codelist behavior, or its shared planner case.
- The type is a virtual single option with internal OID `1`; it is not a `CodeList` / `CodeListOption` feature and does not create option-level aCRF annotations.

#### 2. Signatures

```python
# Backend persistence / rendering
field_type: str = "复选"
checkbox_label: Optional[str]  # VARCHAR(255), nullable
resolve_checkbox_label(field_def) -> str
is_default_value_supported(form_field) -> bool
# export: "□" + resolve_checkbox_label(field_def)
```

```javascript
// Frontend rendering / layout
renderCtrl({ field_type: '复选', label, checkbox_label }) // `□${checkbox_label || CHECKBOX_DEFAULT_TEXT}` (✔)
isChoiceField('复选') // false
isDefaultValueSupported('复选', inlineMark) // false
computeFieldControlWeight(field) // max(computeChoiceAtomWeight(text, false), FILL_LINE_WEIGHT)
```

#### 3. Contracts

- `checkbox_label || '✔'` is the sole text fallback on both stacks (`CHECKBOX_DEFAULT_TEXT` / `field_rendering.CHECKBOX_DEFAULT_TEXT`). An empty string is equivalent to no custom text and renders the default `✔`; `label` is no longer a fallback and `label_override` never replaces checkbox control text.
- `codelist_id` is always `null`; the type MUST stay outside `isChoiceField()` and choice/default-value UI, validation, option loading, and codelist merge paths.
- A checkbox renders as a normal two-column field (`label | □text`), including preview and eCRF Word export. aCRF remains field-variable annotation only.
- Default values are forbidden even when `inline_mark` is true. The inline shortcut must not override the checkbox exclusion, or preview/export and planner text drift.
- Both planners use the marker-plus-resolved-text choice-atom weight and retain `FILL_LINE_WEIGHT` as the minimum. Add/change shared cases only in `frontend/scripts/generatePlannerFixtures.mjs`, then regenerate `backend/tests/fixtures/planner_cases.json`.
- `复选` is created in the field library / form designer for manual authoring; DOCX import may synthesize it only when project `db_type` is 「其他」 through deterministic parse-time multiselect splitting. Word-import type overrides and AI type allowlists no longer exist; retired write-input rejection is defined in §4, not a second admissible-type list here.
- Type-switch cleanup is enforced on BOTH stacks, not only the editor: the model `@validates("field_type")` clears `codelist_id` when switching to `复选` and clears `checkbox_label` when switching away, mirroring frontend `syncFieldTypeSpecificProps`. A partial `PUT` that changes only `field_type` must not leave stale type-specific data server-side.

#### 4. Validation & Error Matrix

| Condition | Expected behavior |
| --- | --- |
| `checkbox_label` is `null` or `""` | Render `□` plus the default character `✔`; no stored label copy is required. |
| Custom `checkbox_label` is present | Render `□` plus the custom text on preview/export; use that text for planner weight. |
| Create/update/clone/import receives a codelist ID | Persist/remap `None`; do not create, merge, or display codelist options. |
| Checkbox has `default_value`, including an inline field | Ignore it; default-value editor/renderer/weight must remain unavailable. |
| Short checkbox text | Planner demand is at least `FILL_LINE_WEIGHT` on both stacks. |
| Preview/export data adapter omits `label` or `checkbox_label` | Contract violation: fallback text or width becomes incorrect; pass both fields to the renderer. |
| DOCX parser splits a multiselect for project `db_type="其他"` | Deterministic synthesis may create `复选`; preserve parsed labels, field order and codelist-free behavior. |
| `PUT /field-definitions/{id}` switches `复选` → other type | Model validator clears `checkbox_label` server-side even when the payload omits it. |

#### 5. Good / Base / Bad Cases

- **Good**: `{field_type: '复选', label: '已签署', checkbox_label: '本人已确认'}` renders `□本人已确认`, has null codelist, and uses that atom's shared planner weight.
- **Base**: `{field_type: '复选', label: '已签署', checkbox_label: null}` renders `□已签署` and uses the same fallback for export and width planning.
- **Bad**: add `复选` to `isChoiceField()` or let `inline_mark` make its default value usable; this routes a virtual control into dictionary/default-value behavior and causes preview/export drift.

#### 6. Tests Required

- Backend: field-definition API rejects/clears a codelist for `复选`, enforces nullable/max-255 `checkbox_label`, and preserves it through copy/import.
- Backend: `test_db_type_field_policy.py` preserves deterministic multiselect splitting for 「其他」; `test_docx_import_contract.py` preserves log-row positions and parsed choice fields/options without type overrides.
- Backend: `test_width_planning.py` asserts fallback/custom choice-atom weight and ignores inline default text; export tests assert literal `□` plus resolved text and no option OID annotation.
- Frontend: `frontend/tests/checkboxFieldType.test.js` asserts rendering/HTML escaping, `isChoiceField === false`, default-value exclusion with `inlineMark=true`, type-switch cleanup, preview adapters, and the fixture generator case.
- Shared planner: regenerate with `node frontend/scripts/generatePlannerFixtures.mjs`; run `backend/tests/test_width_planning.py` and `frontend/tests/columnWidthPlanning.test.js`.

#### 7. Wrong vs Correct

**Wrong**

```javascript
if (inlineMark) return true // makes every inline type default-value capable
if (isChoiceField(fieldType)) return renderChoice(field)
```

**Correct**

```javascript
if (fieldType === '复选') return false // before the inline default-value shortcut
if (fieldType === '复选') return `□${checkboxLabel || label || ''}`
```

---

### 10. OID / Identifier Charset Validation

# Backend (schemas/_common.py + schemas/codelist.py)
# Frontend (composables/oidValidation.js)

OID 字符集校验是一份**作用域契约**：只有「机器标识」类字段受 `^[A-Za-z0-9._-]+$` 约束，「人读」类字段不约束。

| 字段 | 校验 | 说明 |
|------|------|------|
| `form.code` | 严格（可选） | Create/Update schema，空/空白→None |
| `field_definition.variable_name` | 严格（Create 必填 / Update 可选） | 进入 `annotation_positions` 的 key，**必须保留严格校验** |
| `codelist.code` | 严格（可选） | 码表级 OID |
| `codelist_option.code` | **自由文本**（仅 strip + 空→None） | 与标签 `decode` 一致不限制字符内容 |

自由文本语义由 `normalize_optional_free_code` / `optional_free_code_validator`（后端）承载，前端选项级不调用 `isValidOptionalOid`。

**Common Mistake：直接删掉选项 code 的 validator**。`mode="before"` validator 同时承担 `str()` 转型、`.strip()`、`""→None` 三项职责：
- `.strip()` 保护三元组唯一约束 `(codelist_id, code, decode)` 不产生肉眼相同的重复行；
- `""→None` 保持 SQLite 中 NULL（互不冲突）语义，且 `import_service._build_codelist_option_signature` 的 `(index, code, decode)` 模板导入去重签名依赖 `None` vs `""` 的可区分性——直接删会导致重复导入产生「名称（导入）」副本。

**Label (`标签`) OID 是系统托管的占位值**（两侧契约）：

- `field_definition.variable_name` for `标签` is a system placeholder; the frontend never sends a user-typed OID for a label (`formDesignerPropertyEditor.js`: `SYSTEM_FIELD_VARIABLE_NAME_RE`, `ensureLabelVariableName`, `buildLabelOidSession`, `applyLabelOidTransition`, wired in `FormDesignerTab.vue` via the controlled type selector).
- Backend startup (`src/database.py::_normalize_label_variable_names`, called from `init_db()` after `_normalize_log_row_presentation`) re-mints every label OID that is not a placeholder: idempotent, label rows only, per-project unique through `generate_code("FIELD")` with collision retry.
- Shared prefix rule (must stay identical on both sides): `^FIELD_\d{14}_[A-Z0-9]{6}` — matches `generate_code("FIELD")` / `genFieldVarName()` output plus system-derived suffixes (new field copies mint `_COPY`, `_COPY1`; legacy lowercase `_copy`, `_copy2` stay matched; `_IMP`).
- Tests: `frontend/tests/designerLabelOid.test.js` (frontend rule, command routing, wiring) and `backend/tests/test_label_variable_name_migration.py` (backend rule, normalization). Labels imported from older templates / project `.db` files keep their source OIDs until the next backend restart runs the normalization.

#### Uppercase OID authoring

##### 1. Scope / Trigger

Apply ASCII casing whenever users author a field, form, codelist, unit, or visit OID. The nine controls are the field-library card, designer field autocomplete, three designer form entries (create/edit/inline), codelist create/edit, unit card, and visit card. Codelist **option** codes remain free text even where the UI labels them OID. No migration, response/ORM interceptor, read-time alias, or import normalization is authorized by this contract.

##### 2. Signatures

- Frontend `oidValidation.js::toUpperAsciiOid(value) -> string` converts only `[a-z]`, preserving whitespace/non-ASCII; nullish input yields `''`.
- Backend `schemas/_common.py::upper_ascii_oid(value: object) -> str | None` and `normalize_changed_oid(new_value: object, current_value: str | None) -> str | None` apply at actual authoring write branches, not shared snapshot validators.
- Ordinary entity create/update routes use these helpers; forms share `_apply_form_update` for PUT/PATCH. New field-profile `create_or_restore` without `preferred_definition_id` normalizes before lookup/creation.

##### 3. Contracts

- New OIDs and genuinely changed updates store ASCII uppercase. An omitted update key is skipped by its caller; explicit `None` retains existing clear semantics; an exact echo preserves the existing identifier, including lowercase. Existing schema charset/blank handling is unchanged; unit/visit codes gain no new charset restrictions.
- UI conversion changes actual bound state/DOM/payload only on user input. Loaded values and candidate hydration retain exact identity. The designer autocomplete uses `:model-value` plus `@update:model-value`: its `input` event precedes its model update, so an `@input` conversion alone can be overwritten. Its raw `fetch-suggestions` query may still carry the typed case; that is harmless because `searchRanking.js` case-folds and selecting a candidate restores the exact source identity.
- Pure binding, profile `update_shared`, preferred-ID history replay/restoration, restore-batch snapshots, imports, whole-project clones, annotation keys, and reads/exports preserve source casing. Keep shared validators case-preserving because `FieldDefinitionCreate` / `DefinitionPayload` also validate exact historical snapshots (§15).
- Identity stays case-sensitive (the per-project unique constraints use SQLite's default BINARY collation): a legacy lowercase `ae01` and a newly authored `AE01` are distinct identifiers. Typing `ae01` therefore authors `AE01` — a separate definition or code, not a conflict with the legacy row. Reusing the legacy field definition requires explicitly selecting it as a designer candidate, and editing that candidate's OID afterwards follows the existing fork path. There is no case-folded lookup, merge, migration, or silent rebinding; changing that policy is a separate product decision.
- Newly minted field-copy OIDs use an uppercase source plus `_COPY`, `_COPY1`, etc., consistently in `fieldDefinitionAutocomplete.js::buildCopyVariableName` and the field-copy endpoint. Collision sets remain exact/case-sensitive; do not rewrite existing `_copy` values or human-readable names.
- Keep Saimeisi maxlength/save caps and unchanged-value exemptions. Casing does not authorize bypassing ownership, transaction, fork/explicit-candidate, or horizontal-table guards.

##### 4. Validation & Error Matrix

| Input/state | Required outcome |
| --- | --- |
| New/changed `ae_01.a-b` | DOM and persisted authoring value `AE_01.A-B` |
| Legacy `oldcl` echoed unchanged, or key omitted | Remains `oldcl`; unrelated edits do not rename it |
| `ß` in an already charset-restricted OID | Existing 422/UI validation; never expand to ASCII `SS` |
| Normalized new OID collides with an existing exact uppercase OID | Existing transactional conflict response; no overwrite, implicit bind, or case-folded merge |
| Legacy lowercase `ae01` exists; user enters `ae01` as a new OID | Stored as a distinct `AE01`; the `ae01` row is unchanged (no conflict, merge, or rebind) |
| Option `opt_a`, symbol `kg`, source snapshot/annotation key | Original value preserved |
| Saimeisi manual field/form input beyond 8/10 | Existing entry/save limits; long unchanged baselines still load intact |

##### 5. Good / Base / Bad Cases

- **Good:** convert actual user input and new/changed write payloads, then use exact identity/uniqueness checks.
- **Base:** metadata-only save of a loaded lowercase definition or selection of a lowercase candidate preserves its identity and existing history semantics.
- **Bad:** CSS-only uppercase, Unicode-wide `.upper()`/`.toUpperCase()` on the entire input, global uppercase schema validators, or uppercasing all existing-name/candidate sets.

##### 6. Tests Required

`backend/tests/test_oid_uppercase.py` covers helpers, authoring writes, form PUT/PATCH, omitted/exact-echo legacy updates, non-ASCII rejection/preservation, profile conflicts/snapshots and copy ladders. Frontend `oidUppercase.test.js` / `component/OidUppercase.spec.js` cover helpers, nine-control wiring and real DOM/payload behavior, legacy hydration/candidate binding, and free-text exclusions. Keep `OidEditSave.spec.js`, `designerLabelOid.test.js`, copy/history tests and §15 guard/restore regressions green. Browser acceptance uses disposable data and checks actual DOM plus persisted API values; do not claim an OS clipboard test from a synthetic paste-style input event.

##### 7. Wrong vs Correct

Wrong: `return str(value).upper()` inside a reused snapshot validator silently renames legacy snapshots and can expand Unicode.

Correct: keep the validator unchanged; normalize only an actually submitted authoring update:

```python
if "code" in payload:
    payload["code"] = normalize_changed_oid(payload["code"], entity.code)
```

---

### 11. Recycle-Bin Cleanup Policy

**Contract ID**: `recycle-bin-cleanup-policy`

| Aspect | Backend | Frontend |
|--------|---------|----------|
| **File** | `backend/src/config.py`, `backend/src/routers/admin.py`, `backend/src/services/recycle_bin_cleanup_service.py` | `frontend/src/components/AdminView.vue` |
| **Purpose** | Persist policy, run cleanup, expose preview/stats | Configure policy, show preview, display recycle-bin estimated size |

**Shared Canonical Values**:

```python
# Backend (config.py)
DAYS_PER_MONTH = 30
DAYS_PER_YEAR = 365
RecycleBinAgeUnit = {"day", "month", "year"}
RecycleBinSizeUnit = {"MB", "GB"}
```

```javascript
// Frontend (AdminView.vue select values)
['day', 'month', 'year']
['MB', 'GB']
```

**Contract Rules**:
1. Age units are canonicalized as `day` / `month` / `year`; size units as `MB` / `GB`.
2. `month` is exactly 30 days and `year` is exactly 365 days on both stacks; no calendar-month / leap-year logic.
3. Recycle-bin rows expose `estimated_size_bytes`; the frontend must label it as an estimate (`大小（估算）`).
4. The size estimate is not the real SQLite-file delta; UX copy and docs must say so. It excludes C6 private quick/protection payloads, reviews, receipts and status; its algorithm/API is unchanged, and quick-history stored bytes are reported separately by §18.
5. Frontend policy forms must use the canonical values above; only the user-facing labels may be Chinese (`天/月/年`).
6. The backend tuning constant `ROW_OVERHEAD_BYTES` belongs to the estimate algorithm contract; if it changes materially, docs/tests should be updated together.
7. A project over the C6 H3 quick-history limit (§18) is never purged automatically, never causes another project to be selected in its place, and is shown as blocked in the preview and the list.

**Synchronization Checklist**:
- [ ] Keep `RecycleBinAgeUnit` / `RecycleBinSizeUnit` values aligned with the frontend `el-option value`s
- [ ] Keep `DAYS_PER_MONTH=30` / `DAYS_PER_YEAR=365` aligned in backend logic and frontend help text
- [ ] Keep `estimated_size_bytes` field name aligned across backend response models and frontend table rendering
- [ ] Keep preview/save endpoints aligned: `/api/admin/recycle-bin/cleanup-policy`, `/api/admin/recycle-bin/cleanup/preview`
- [ ] Run backend tests: `test_recycle_bin_cleanup.py`, `test_recycle_bin_policy_api.py`
- [ ] Run frontend tests: `adminViewStructure.test.js`, `recycleBinCleanupPolicy.test.js`, `byteSize.test.js`

---

### 12. Template Field Search Index

**Contract ID**: `template-field-search`

| Aspect | Backend | Frontend |
|--------|---------|----------|
| **Files** | `backend/src/routers/template_fields.py`, `backend/src/services/template_field_index_service.py` | `frontend/src/composables/templateFieldSearch.js`, `frontend/src/components/TemplateFieldSearchDialog.vue` |
| **Purpose** | Read-only index of all usable template-library fields via `GET /api/template-fields` (auth `get_current_user` only, no project scope) | Non-modal draggable 「模板字段查询」 dialog: OID / label / source-form-OID search, inline source lines, click-cell-to-copy |

**Scope / Trigger**: touching any of the four files above, the `TemplateFieldSource` response shape, the template-search ranking composition, or the 来源 column display.

**Signatures**:

```python
GET /api/template-fields -> TemplateFieldIndexResponse                       # backend/src/routers/template_fields.py
build_template_field_index(template_path: str) -> List[dict]                # backend/src/services/template_field_index_service.py
class TemplateFieldSource(BaseModel):                                       # form_code: Optional[str] = None
    project_name: str; project_version / form_name / form_code / display_label: Optional[str]
```

```javascript
rankTemplateFieldMatches(entries, keyword) -> object[]   // frontend/src/composables/templateFieldSearch.js
templateFieldSearchTexts(entry)                          // field candidates: variable_name + label + label_aliases
templateFieldFormCodes(entry)                            // form candidates: sources[].form_code only
formatTemplateFieldSource(source) -> string              // 'form_code form_name（显示为：xx）' / name-only / 仅字段库
```

**Response Shape** (`TemplateFieldIndexResponse { entries: TemplateFieldEntry[] }`): each entry carries `key` (`"<project_id>:<definition_id>"`), `variable_name`, `label`, `field_type`, `integer_digits`, `decimal_digits`, `date_format`, `checkbox_label`, `codelist_name`, `options` (`{code, decode}`), `unit_symbol`, `label_aliases` (deduped form-level `display_label`s in first-seen order), and `sources` (`{project_name, project_version, form_name, form_code, display_label}`; `form_code: string | null` is `form.code` after whitespace cleanup — `null` when the form has no OID, the value is blank, the legacy `form.code` column is missing, or the source is library-only (`form_name: null`, which means the definition exists only in the project field library)).

**Exclusion Rules**: `标签`-type field definitions, log rows (`form_field.is_log_row`), and soft-deleted projects (`project.deleted_at` non-null) never appear in the index.

**Merge Rule**: definitions whose displayed attributes are all identical (`variable_name`, `label`, `field_type`, `integer_digits`, `decimal_digits`, `date_format`, `checkbox_label`, `codelist_name`, the full option list, `unit_symbol`) merge into one entry — `sources` accumulate and `label_aliases` dedupe; any difference keeps separate rows. Entry order follows template order (project id → form order → field order; library-only definitions last within each project).

**Contract Rules**:

1. The endpoint is strictly read-only: the template `.db` is opened through `ImportService._open_template_session` (whitelist + compatibility + `PRAGMA query_only`) and must never be written to or migrated.
2. Error semantics: 400 未配置模板库 / 404 文件不存在 / 400 路径无效 / 400 `code=TEMPLATE_INCOMPATIBLE` / 500 generic — the filesystem path must never leak into a response.
3. Legacy-column tolerance: `project.deleted_at`, `form_field.label_override`, `field_definition.checkbox_label`, and `form.code` are probed via `PRAGMA table_info` and treated as `NULL` when absent — a missing `form.code` column must never block the index or mutate the template.
4. Frontend search composes the shared `searchRanking.js` unchanged: field-level candidates (`variable_name + label + label_aliases`) and source-form-OID candidates (`sources[].form_code`) are ranked separately by `rankFuzzyMatches`, then partitioned into strong (normalized candidate contains the keyword) vs weak (shared fuzzy tiers) and concatenated as field-strong → form-strong → field-weak → form-weak, deduplicated by first reference (`rankTemplateFieldMatches` in `templateFieldSearch.js`). Form names, project names, and versions are never search candidates. An empty keyword returns all entries in template order; pagination is fixed at 50 per page.
5. Click-cell-to-copy (toast 「已复制 …」) goes through `clipboardCopy.js`; the 来源 column renders inline read-only multi-line sources (`formatTemplateFieldSource`: `form_code form_name（显示为：xx）`, name-only when the OID is missing, `仅字段库` for library-only) with wrapping and no truncation, popover, or copy behavior.

**Validation & Error Matrix**:

| Condition | Expected behavior |
|---|---|
| Unauthenticated request | 401 via `get_current_user` (no project scope, any regular/admin user allowed) |
| No template library configured | 400 未配置模板库 |
| Configured file missing | 404 文件不存在 |
| Path outside whitelist / not `.db` | 400 路径无效 |
| Incompatible template schema | 400 `code=TEMPLATE_INCOMPATIBLE` |
| Unexpected service error | 500 generic; the filesystem path never appears in any response |
| Form has populated `code` | `sources[].form_code` = whitespace-stripped value (blank/NULL → `null` via `_clean_optional`) |
| Legacy template lacks the `form.code` column | Index still returns 200 with `form_code: null` everywhere; template bytes unchanged, no `ALTER TABLE` |
| Library-only definition | One source with `form_name: null`, `form_code: null`, `display_label: null` |
| Blank keyword | Original template order; page reset on keyword change; 50 rows per page |

**Good / Base / Bad Cases**:

- **Good**: a current template with `FCODE_MAIN` / NULL / blank-OID forms surfaces `FCODE_MAIN`, `null`, `null`; searching `DM` lists the field-substring hit before the form-OID-exact hit before any fuzzy hit, once each.
- **Base**: form without OID renders its name only; both absent renders `仅字段库`; a definition on two forms of merged projects shows two source lines with each form's own OID.
- **Bad**: `ALTER TABLE` on the template to "fix" a missing column; feeding `[...fieldTexts, ...formCodes]` into a single `rankFuzzyMatches` call; adding form names / project metadata as candidates; reintroducing a 来源 popover or copy behavior.

**Wrong vs Correct** (search composition):

```javascript
// Wrong — one merged candidate list: a form-OID exact match (tier 0) would outrank a
// field substring match (tier 1), breaking the user-selected group priority.
rankFuzzyMatches(entries, kw, (e) => [...templateFieldSearchTexts(e), ...templateFieldFormCodes(e)])

// Correct — rank both domains separately with the unchanged shared ranker, partition
// strong/weak, concatenate fieldStrong → formStrong → fieldWeak → formWeak, dedup by
// first reference. Within-group quality/ordering stays owned by searchRanking.js.
```

**Test Assertion Points**:

- Backend `backend/tests/test_template_field_index.py`: populated/NULL/blank codes in multi-source entries; merged-source codes; library-only `null`; legacy missing-`form.code` fixture must rebuild the `form` table FK-safe (`PRAGMA legacy_alter_table = ON`; referencing FKs still target `form`; `PRAGMA foreign_key_check` empty) and leave source bytes unchanged; API response keys include `form_code` serialized as `string | null`.
- Frontend `frontend/tests/templateFieldSearch.test.js`: four-group order (field substring beats form exact; form exact beats field subsequence/typo); field-weak + form-strong dual hit lands in group 2 exactly once; exact-before-substring inside strong groups; shared fuzzy quality (span, then edit distance) inside weak groups; equal-rank ties stable; merged multi-source form hits; typo-tolerance-aware expectations (3-char keyword ±1 edit); metadata exclusion; blank/whitespace keyword; no input mutation; inline formatting fallbacks; dialog wiring without popover/copy.

**Synchronization Checklist**:
- [ ] Keep the entry field list aligned between the backend `TemplateFieldEntry` schema and the `templateFieldSearch.js` consumers
- [ ] Keep exclusion / merge semantics aligned when changing either side
- [ ] Keep error mapping path-free when touching `template_fields.py`
- [ ] Run backend tests: `backend/tests/test_template_field_index.py`
- [ ] Run frontend tests: `frontend/tests/templateFieldSearch.test.js`
---
### 13. Date/Time Format Options

**Contract ID**: `date-time-format-options`

| Aspect | Backend | Frontend |
|--------|---------|----------|
| **File** | `backend/src/database.py` (`_DATE_FORMAT_CANONICALS`), `backend/src/services/field_rendering.py`, `backend/src/services/export_service.py`, `backend/src/services/docx_import_service.py` (`_detect_field_type`) | `frontend/src/composables/dateFormatOptions.js`, `frontend/src/components/FieldsTab.vue`, `frontend/src/components/FormDesignerTab.vue`, `frontend/src/composables/useCRFRenderer.js` |
| **Purpose** | Normalize stored formats, render export placeholders, detect formats on Word import | Single option-list source, preview placeholders, editor normalization |
| **Validation** | `backend/tests/test_date_format_migration.py`, `backend/tests/test_date_time_placeholder.py`, `backend/tests/test_docx_import_rules.py` | `frontend/tests/dateTimeHourFormat.test.js` |

**Shared Option Lists** (`dateFormatOptions.js` is the single source; the backend contract test parses this file with a regex — keep the literal `key: ['…']` shape):

- 日期: `yyyy-MM-dd`, `MM/dd/yyyy`, `dd/MMM/yyyy`, `dd-MMM-yyyy`, `yyyy/MM/dd`
- 日期时间: `yyyy-MM-dd HH:mm:ss`, `yyyy-MM-dd HH:mm`, `yyyy-MM-dd HH`, `yyyy/MM/dd HH:mm:ss`, `dd/MM/yyyy HH:mm:ss`
- 时间: `HH:mm:ss`, `HH:mm`, `HH`, `hh:mm:ss AP`, `hh:mm AP`, `hh AP`
- Defaults stay 日期 `yyyy-MM-dd` / 日期时间 `yyyy-MM-dd HH:mm` / 时间 `HH:mm`.

**Placeholder parity** (preview `renderCtrl` ↔ export `render_date_time_placeholder`):

| field_type | date_format | Preview | Export |
|---|---|---|---|
| 日期时间 | `yyyy-MM-dd HH` | `\|__\|__\|__\|__\|年\|__\|__\|月\|__\|__\|日  \|__\|__\|时` | same |
| 时间 | `HH` | `\|__\|__\|时` | same |
| 时间 | `hh AP` | `\|__\|__\|时  AP` | `\|__\|__\|时` |

Precision resolution (`resolve_time_precision`): `ss` (case-insensitive) → second; standalone `h`/`hh` token → hour; otherwise minute (legacy fallback).

**Contract Rules**:
1. Adding/changing a date-format option must update `dateFormatOptions.js`, the backend `_DATE_FORMAT_CANONICALS` map (lowercase key → canonical spelling), and both contract tests together.
2. Word import recognizes hour-only placeholders strictly: `…日  |__|__|时` (regex `日\s*\|__\|__\|时$`) → 日期时间 `yyyy-MM-dd HH`; a cell that is exactly `|__|__|时` → 时间 `HH`; `|__|__|小时` stays 数值. 12-hour formats cannot be detected because the export omits `AP`.
3. Control weights for 日期 / 日期时间 / 时间 equal the weight of the exported placeholder text on both stacks (§1); accepted consequence: seconds-precision exports get slightly wider control columns than the pre-hour-format constants.
4. **Accepted AP gap**: 12-hour formats render `  AP` in preview but not in the Word export (`hh AP`: preview 13 / export 9); the export also always prints 年月日 order regardless of the date pattern. Both gaps are documented, accepted divergences.
5. Copy / project `.db` import / template import pass `date_format` through verbatim; stored values change only via the idempotent case normalization at startup.

**Synchronization Checklist**:
- [ ] Update `dateFormatOptions.js` (single literal source) — no local copies in `FieldsTab.vue` / `FormDesignerTab.vue`
- [ ] Update `_DATE_FORMAT_CANONICALS` and let `test_canonical_map_covers_frontend_option_lists` re-parse the JS module
- [ ] Keep `render_date_time_placeholder` / `resolve_time_precision` byte-equivalent with `renderCtrl` output for every listed format
- [ ] Regenerate `planner_cases.json` via `frontend/scripts/generatePlannerFixtures.mjs` when placeholder text changes (diff must only add cases)
- [ ] Run `backend/tests/test_date_time_placeholder.py test_date_format_migration.py test_docx_import_rules.py test_width_planning.py test_export_service.py`
- [ ] Run `frontend/tests/dateTimeHourFormat.test.js` and `frontend/tests/columnWidthPlanning.test.js`

---

### 14. Reference-Aware Delete Guard

**Contract ID**: `reference-delete-guard`

| Aspect | Backend | Frontend |
|--------|---------|----------|
| **File** | `backend/src/services/field_definition_reference_service.py` (`collect_field_definition_references`), `backend/src/routers/codelists.py`, `backend/src/routers/units.py`, existing field/form reference + delete endpoints | `frontend/src/composables/referenceDeleteGuard.js` (pure, message box injected), `CodelistsTab.vue`, `UnitsTab.vue`, `FieldsTab.vue`, `FormDesignerTab.vue` (8 handlers), `styles/main.css` (`.reference-delete-box`) |
| **Purpose** | Make the reference-query scope equal the delete-guard scope; opt-in `include_unplaced` mode | Gate single deletes on any reference; partition batches into blocked (notice only) + deletable (one grouped confirm) |
| **Validation** | `backend/tests/test_reference_delete_contract.py`, `backend/tests/test_batch_delete_isolation.py` | `frontend/tests/referenceDeleteGuard.test.js`, `frontend/tests/referenceDeleteWiring.test.js` |

**Shared invariant (locked by tests)**: for each of 字典 / 单位 / 字段 / 表单, `set(batch_references.keys()) == {ids the DELETE guard rejects}` for in-project ids, and a single `references` list is non-empty iff `DELETE` returns 409. Guard scope: codelist/unit = any `FieldDefinition.codelist_id/unit_id` (including library-only unplaced definitions), field = any `FormField`, form = any `VisitForm`.

**Contract Rules**:

1. `include_unplaced: bool = False` exists on exactly the four codelist/unit reference endpoints (`GET …/{id}/references`, `POST …/batch-references`). `False` (default) keeps the historical inner-join placed-only row set byte-identically — every edit-impact consumer (`updateCl`, `updateOpt`, `saveUnit`, field-library/designer quick-edit codelist) stays on the default and must never pass the flag. `True` outer-joins `FieldDefinition → FormField → Form`; an unplaced definition yields one row with `form_name: null, form_code: null`.
2. Row shape is unchanged in both modes: `{form_name, form_code, field_label, field_var}`; batch response stays `{<id>: [rows]}` (JSON keys are strings; unreferenced ids are absent); no `ORDER BY` is added.
3. Frontend delete flows are the only `include_unplaced=true` callers. The frontend gate condition is `refs.length > 0`; unplaced-only references render as `字段库-字段名(变量名)` via `formatFieldReference`.
4. Single delete: references → blocked alert (`无法删除` / `知道了`) with NO confirm and NO delete call when referenced; exactly one confirm then `api.del` when clear. Field/form blocked texts: `该字段被以下表单引用，需先从相关表单中移除该字段：` / `该表单被以下访视引用，需先从相关访视中移除该表单：`.
5. Batch delete: snapshot selection → `batch-references` (codelist/unit with `?include_unplaced=true`) → `confirmReferenceAwareBatchDelete` (all-blocked → alert only, no request; none-blocked → original `确认删除选中的 N 个X？`; mixed → one two-section dialog, button `删除 N 个X`) → POST only the approved `deleteIds` to the unchanged all-or-nothing `batch-delete` endpoint (409 stays as the race net) → partial success toast `已删除 N 个X，M 个被引用的X未删除`, where N is the backend's `{deleted}` response count and M is the preflight blocked count (`items.length - toDelete.length`), never `items.length - deleted` (concurrently vanished ids were never referenced); property card / designer canvas clears only when its id was actually deleted.
6. Authorization: every reference endpoint requires user→project ownership BEFORE the resource-membership query; a foreign project id is 403 and a missing own resource is 404 in both flag modes (`get_codelist_references` runs `verify_project_owner` before `_get_codelist_with_project_check`). Authenticated ≠ authorized — see `.trellis/spec/backend/auth-security.md` → "Ownership Before Resource Membership Queries".
7. Unchanged on purpose: backend 409 guard texts, batch-delete all-or-nothing semantics, field/form reference endpoints, and every default-response edit-impact consumer.
8. Batch-delete id isolation: the four batch-delete endpoints (codelist / unit / field / form) run the 409 reference pre-check only over ids already proven to belong to the path project; foreign-project or nonexistent ids are silently ignored — 200 with a smaller `deleted`, never 409 / 403 / 404. Letting foreign ids into the pre-check would make the 409-vs-200 difference a cross-tenant "is it referenced?" oracle. Locked by `backend/tests/test_batch_delete_isolation.py`: a foreign referenced id and a foreign unreferenced id return byte-identical 200 `{"deleted": 0}`; a mixed own + foreign request deletes only the own ids; the caller's own referenced ids still 409.

**Synchronization Checklist**:
- [ ] Changing a guard's reference scope → sync the matching reference query (`field_definition_reference_service.py` for codelist/unit) and the partition contract test
- [ ] Adding a new gateable entity → reuse `referenceDeleteGuard.js` helpers; never fork a second partition/alert implementation
- [ ] New frontend consumer of codelist/unit `references` → decide explicitly: delete gate (`?include_unplaced=true`) vs edit-impact notice (default, no flag)
- [ ] Dialog/CSS changes → keep `.reference-delete-box` rules (`--el-messagebox-width` + explicit `width: var(--el-messagebox-width)` + `max-width`, `white-space: pre-line`) in sync with the helper's message text model
- [ ] Run `backend/tests/test_reference_delete_contract.py` and `frontend/tests/referenceDeleteGuard.test.js` + `referenceDeleteWiring.test.js`
- [ ] Executable behavior detail lives in `.trellis/spec/frontend/component-guidelines.md` → "Delete Confirmation Dialogs and Reference-Aware Delete Gating" — keep the two in sync rather than duplicating it here

**Validation & Error Matrix**:

| Change | Required validation |
|--------|---------------------|
| Guard or reference-scope change | `test_reference_delete_contract.py` (partition contract, flag semantics, default-mode historical shape, cross-project isolation) |
| Helper message/dialog change | `referenceDeleteGuard.test.js` (all four dialog cases, truncation, dismissal semantics) |
| Handler wiring change | `referenceDeleteWiring.test.js` + `projectDeleteConfirmation.test.js` + `fieldsTabMultirefThreshold.test.js` |
| Batch-delete pre-check scope change | `test_batch_delete_isolation.py` (foreign referenced/unreferenced ids → identical 200 `{"deleted": 0}`; mixed own+foreign deletes only own; own referenced still 409) |
| Default response shape change | Forbidden without migrating all edit-impact consumers; historical-shape test must stay green |

---

### 15. Horizontal-Table Edit Guard and Atomic Restoration

**Contract ID**: `single-inline-table-edit-guard`

| Backend | Frontend | Shared fixture |
|---------|----------|----------------|
| `src/services/inline_table_guard.py`, `field_restore_service.py`, `field_profile_service.py`, `routers/fields.py`, `schemas/field.py` | `src/composables/formFieldPresentation.js`, `src/components/FormDesignerTab.vue` | `backend/tests/fixtures/inline_table_block_cases.json` |

**Scope / trigger**: edits that create, normalize, reorder or restore form-field instances. This is an edit constraint, not a rendering algorithm or migration.

**Policy**:

- In actual `(order_index, numeric id)` order, count continuous runs of truthy/nonzero `inline_mark` values. Adjacent marked fields form one horizontal block. Ordinary two-column sections do not count; disabled label/log rows are separators.
- Accept exactly `after_count <= max(1, before_count)`. The baseline is the current form at each edit/replay, never the old history snapshot. Legacy forms can retain/reduce their count, but cannot grow it again after repair.
- Count noncanonical integer markers conservatively without rewriting them; canonical 0/1 grouping agrees with §5. Do not claim existing preview/export parity for noncanonical markers or revive inactive unified rendering.
- Direct create, normalized profile create/update, reorder and restoration capture the count before mutations and validate the flushed final rows inside the caller's `get_session()` transaction. Services never commit. Final normalization matters even when `inline_mark` is omitted from the request.
- Plain deletion, shared-definition-only updates, template/Word/project imports, whole-form copies and whole-project copies keep their existing behavior. No global ORM guard, migration, bypass flag or historical-count exemption.
- Violation is HTTP 400 with `detail`: `单个表单最多允许一个横向表格，本次操作会新增横向表格，已取消操作`.

**Atomic restoration API**:

```typescript
POST /api/forms/{form_id}/fields/restore-batch
{
  "items": [
    { "form_field": /* FormFieldCreate */, "field_definition": /* FieldDefinitionCreate or null */ }
  ]
}
// HTTP 201: FormFieldResponse[] in REQUEST order, with new instance IDs
```

- `items` has 1–500 entries; the envelope/item reject unknown sibling keys. Nested snapshots reuse existing field/OID/color validators.
- Form/project ownership is checked before restoration. Existing definitions must belong to that same authorized project and are never rewritten. Null definitions are permitted only for log rows. Missing regular definitions return 404; only missing label definitions may be recreated from a label snapshot.
- Label fallback cannot bypass an existing foreign definition ID. Recreated definitions' codelist/unit links are project-scoped; identity/OID/duplicate-binding conflicts return 409. Schema errors return 422; ownership follows existing 403/404 conventions.
- Restore all instances, required labels and insertion-order shifts in one request transaction; check final layout once. Any failure persists none of these effects. Preserve snapshot instance attributes, including legacy markers. Return request order even when execution sorts by insertion position.

**UI / history**:

- Preflight marker, type/candidate, quick-edit, draft/copy and drag/Ctrl+arrow changes before accepting invalid local state. Check both persisted and visible editor projections: an unsaved type separator must not let a different field's toggle or reorder create an extra visible block. Evaluate copied drafts at their fractional/intended insertion position, not raw array append position; both previews use sorted projections. Reject invalid copies before save/discard prompts as well as rechecking afterwards.
- Preserve the marker across an unsaved supported-type → structural-type → supported-type round trip; validate the prospective restored marker before accepting the return transition.
- Reject only the offending operation and its dependent type/marker/OID/candidate state. Preserve earlier unrelated labels, colors/defaults, selection and other dirty input. Recheck on Save and handle the same remote reason without success/history pollution. Loading/canceling legacy data must not toast or repair it.
- Single- and batch-delete undo share one restore request. Remap history IDs only after the entire response succeeds; batch mappings park old IDs at temporary tokens before assigning final IDs because SQLite may reuse rowids in a different order. Failure preserves stacks and IDs and skips the unnecessary generic reload; other history operations retain their existing guarded APIs/session checks.
- The UI omits a label fallback snapshot whose OID fails existing create validation, allowing an existing imported/shared definition to be restored by ID without unnecessary revalidation. If that definition is already missing, its invalid OID still cannot be recreated (existing creation-validator limitation); this does not relax server snapshot validation.

**Verification**: `backend/tests/test_inline_table_guard.py`, `test_field_restore.py`, `frontend/tests/inlineTableGuard.test.js`, `tests/component/SingleInlineTableGuard.spec.js`, existing reorder/history/draft/preview tests, and import/whole-copy regressions. Include split/expansion, truthy markers, legacy progressive repair, post-normalization rollback, cross-user/project/link isolation, mixed request-order restores, later-item zero-write failures, narrow dirty-input rollback, and repeated successful undo/redo ID remapping. Use disposable local state for browser acceptance; never inspect or mutate production data.

---

### 16. Agent Tool Boundary and Owner Approval

**Contract ID**: `agent-tool-boundary`

#### 1. Scope / Trigger

Changes to agent credentials, MCP tool DTOs/dispatch, fingerprints, shared proposals, export privacy, the stdio adapter or the owner dialog must be checked together. This boundary edits CRF **design metadata**, never participant records, SQL, arbitrary HTTP/files/system commands, imports/exports or administrator accounts. The first increment has exactly ten tools; dictionary/unit/form/visit writes are not implied by read access.

This file is the project's canonical cross-stack contract registry (root `CLAUDE.md`); keep the executable contract here rather than duplicating it into a second layer spec or JSON fixture. The generated manifest is the shared schema source.

#### 2. Signatures

All HTTP paths below include the backend `/api` prefix. The browser owner uses JWT; agent endpoints accept only agent credentials, with no fallback between the two realms.

| Surface | Signature |
|---------|-----------|
| Manifest | `GET /api/agent/tools` → `{contract_version, tools: [{name, description, permission, inputSchema, outputSchema}]}`; generated by `schemas/agent_tools.py::build_manifest()` |
| Fixed dispatch | `POST /api/agent/tools/{tool_name}` with the registered input DTO; no arbitrary route or tool forwarding |
| Result lookup | `POST /api/agent/operations/{request_id}`, closed body `{tool_name, arguments}` containing the original tool and input; scoped to the same credential/project/tool/canonical input |
| Owner credentials | `GET/POST /api/projects/{project_id}/agent-access/credentials`; POST body `{name, permission?: "read" | "read_write", expires_hours?: number}`; HTTP201 is the only response containing the raw token |
| Owner revoke | `POST /api/projects/{project_id}/agent-access/credentials/{credential_id}/revoke` |
| Owner proposals | `GET /api/projects/{project_id}/agent-access/changes` (paged) and `GET .../changes/{change_id}` (complete immutable detail) |
| Owner decision | `POST .../changes/{change_id}/approve` or `/reject`, body `{proposal_digest: string}` copied from the displayed detail; neither route applies a CRF edit |
| Adapter | `agent_bridge/.venv/bin/python agent_bridge/server.py`; MCP over stdin/stdout, diagnostics to stderr, no network MCP listener |
| Private DB state | `agent_credential`, `agent_operation`, `agent_audit_event`; registration in `models/__init__.py` uses the existing startup table creation |

Tool signatures (all input objects reject unknown keys; the DTO registry defines nested fields):

| Tool | Input | Permission |
|------|-------|------------|
| `crf_list_projects` | `{}`; returns only the granted project | `read` |
| `crf_get_project_outline` | `{project_id}` | `read` |
| `crf_get_form_detail` | `{project_id, form_id}` | `read` |
| `crf_search_field_definitions` | `{project_id, query, limit?, offset?}` | `read` |
| `crf_get_reference_impact` | `{project_id, resource_type: "definition" | "codelist" | "unit" | "form", resource_id}` | `read` |
| `crf_add_form_field` | `{project_id, form_id, source: AddFormFieldSource, instance?: FormFieldInstancePatch, position?, expected_project_fingerprint, request_id}` | `read_write` |
| `crf_update_form_field_instance` | `{project_id, form_field_id, patch: FormFieldInstancePatch, expected_project_fingerprint, request_id}` | `read_write` |
| `crf_reorder_form_fields` | `{project_id, form_id, ordered_form_field_ids, expected_project_fingerprint, request_id}` | `read_write` |
| `crf_preview_shared_definition_change` | `{project_id, definition_id, patch: SharedDefinitionPatch, expected_project_fingerprint, request_id}` | `read_write` |
| `crf_apply_shared_definition_change` | `{project_id, change_id}`; identity is the saved proposal, not a new request ID | `read_write` |

#### 3. Contracts

- **Credential lifecycle**: one owner/project, default `read` and24h, `0 < expires_hours <= 168`, at most20 active grants. Return `crfag_` opaque token once and persist only its SHA-256 hash. Every request revalidates current owner, owner `auth_version`, project/recycle state, expiry and revocation before exposing a cached result. Check both directions of every referenced project link; reject corrupt foreign links instead of filtering them away and continuing a write.
- **Physical transactions**: tool-dispatch reads begin a real SQLite `BEGIN` before authentication and design reads; agent writes and owner grant/decision mutations use `BEGIN IMMEDIATE` before current-state validation. Sessions join the physical connection with `join_transaction_mode="control_fully"`; one outer transaction owns design changes, operation result and audit. SQLAlchemy's logical autobegin alone is not the required SQLite snapshot/write lock.
- **Fingerprint and identity**: SHA-256 canonical project design data covers all design tables and the fixed Project design-column list in `agent_state_service.py` (including `order_index`, `crf_version_date`, `screening_number_format`, `company_logo_path`, `data_management_unit`). Normalize date/time values deterministically; logo paths enter the hash, not tool projections. Exclude timestamps, ownership/lifecycle and private agent bookkeeping. Fingerprints are64 lowercase hex characters. `request_id` matches `^[A-Za-z0-9._:-]{1,64}$` except `.` and `..`; bind it to credential/project/tool and recursively canonicalized **explicit input**, preserving omitted versus explicit null. Same identity/input replays the original result/fingerprint before checking the now-current design fingerprint; a different tool or input is409 `IDENTITY_REUSED`. Current authorization is still mandatory on replay.
- **Result lookup**: use the same64KiB bounded parser as dispatch, then run database work in `run_in_threadpool`. Revalidate credential/current scope, validate the closed lookup body and the registered tool DTO, require the granted `project_id` and matching path/argument `request_id`, then call `bind_or_reject(..., canonical_input_payload(dto))`. Only the four request-ID local-write/preview tools are eligible; read tools and shared apply are rejected. Never compare raw JSON or trust an adapter-computed digest. Return the original closed envelope (fingerprint at the top level), not today's fingerprint; an absent/non-done record is404 `UNKNOWN_OUTCOME`. Lookup creates no operation/audit rows and performs no edit; the former GET route is unsupported.
- **Local edits**: reuse field-profile normalization, existing definition/project/OID rules and §15's final horizontal-block guard. A reorder is a complete unique permutation including log rows. Existing-definition binding, new-definition creation and shared-definition mutation are distinct. Newly authored ASCII OIDs uppercase and obey the Saimeisi field cap; unchanged legacy identities keep their compatibility behavior (§10).
- **Shared proposal**: preview runs the real shared helper/derived effects and final per-instance validation in a savepoint, then rolls back design changes. Persist an immutable semantic diff, complete reference/impact set, base fingerprint, actor/credential/project, contract version, digest and10-minute expiry. Owner approval binds the displayed digest and unchanged baseline; it does not apply. First apply revalidates approval, same issuing credential, actor/project, contract version, expiry, baseline and references; apply/normalize/guard/audit/result commit atomically or all roll back. Duplicate successful apply under a still-valid credential returns the original result/fingerprint, without a second mutation. Explicit nonclearable null is rejected; choice→checkbox may derive codelist removal, but explicitly requesting checkbox+codelist is invalid. Untouched legacy incompatibilities are not silently rewritten.
- **C6 administrator retirement (outside the Agent wire)**: the S3b-1 step (§18 "C6 S3b-1 Expired-Proposal Retirement") may move a long-expired shared proposal to `approval_state='rejected'`.
  - **Long-expired.** `expires_at` is NULL or at least 2 h in the past, on this module's naive local expiry clock.
  - **Row changes.** Only `updated_at` is refreshed; `approved_by`, `approved_at`, status, result, input and digests stay unchanged. The row is kept, so request-ID replay of the preview still returns its original result.
  - **Audit.** One `AgentAuditEvent` per row: the row's credential/project/operation ids, `actor_user_id` NULL, `tool_name='shared_change.expired_retire'`, `result_code='rejected'`, and the administrator's id and username as scalars in `summary_json`.
  - **Wording (disclosed).** A retired proposal reads as an ordinary rejection: owner decide answers 409 `APPROVAL_REJECTED` "该提案已被处理", agent apply 409 `APPROVAL_REJECTED` "提案已被属主驳回". The text does not distinguish an administrator retirement; distinct wording is a post-C6 follow-up (C6 S5 board, "Deferred UI Wording"). Owner DTOs and the Agent wire are unchanged.
- **C6 restore apply (outside the Agent wire)**: the S3b-2b apply (§18 "C6 S3b-2b Restore Apply") changes Agent rows only inside its own restore transaction.
  - **Retirement.** Exactly the reviewed restore set (the `retirement_clauses()` ids whose count and sorted-id digest the review bound, unexpired rows included) moves to `approval_state='rejected'` through one guarded set UPDATE per 500 ids. Only `updated_at` is refreshed, as in S3b-1. Audit: one `AgentAuditEvent` per row with the row's credential/project/operation ids, `actor_user_id` NULL, `tool_name='shared_change.restore_retire'`, `result_code='rejected'`, and `summary_json` `{admin_id, admin_username, reason: "restore_retire", request_id}`.
  - **Pointer detachment (restore-only exception).** Same-project `agent_operation.definition_id` values that point at a definition the restore deletes become NULL, with `updated_at` refreshed. Status, approval, result, digests and `after_fingerprint` stay unchanged, so an applied proposal still replays its original result, and a retired one answers 409 `APPROVAL_REJECTED`. Another project's operation pointing at such a definition refuses the restore (500 `RESTORE_APPLY_INVALID`) before any graph DML; the protection snapshot written earlier in the same transaction rolls back with it. The owner list and detail present a NULL `definition_id` as 0. Nothing else may null an Agent pointer.
- **Wire output**: successful tools return closed `{data, project_fingerprint, warnings}` envelopes generated from `AgentToolSuccess[output_model]`. HTTP domain errors are `{detail, code}`; MCP errors are `isError=true` plus `structuredContent: {error: {message, code}}`, not a fake successful output. Agent responses and handled owner success/validation/domain-error responses use `Cache-Control: no-store`; owner framework422 errors redact input values, and429 preserves `Retry-After`. Proposal list/detail `applied` comes from persisted `after_fingerprint`, never the preview command's internal `status="done"`.
- **Bounds before commit**:64KiB JSON input,1MiB complete tool result/adapter response,500 form fields,500 complete reference/option items, search limit1–100 (default20), and50,000 design rows per table and cumulatively for fingerprints. Do not truncate an impact/proposal and then approve/apply it; reject an over-limit complete operation. Output DTO/byte validation occurs before committing a write.
- **Adapter configuration**: required `CRF_AGENT_API_URL` and `CRF_AGENT_TOKEN`; missing/invalid configuration fails before serving tools without printing values. The URL ends in `/api`, contains no embedded credentials/query/fragment, and requires HTTPS except literal `localhost` or a parsed loopback IP; a `127.` DNS prefix is not a loopback check. Fixed same-origin paths, verified TLS, `trust_env=False`, `follow_redirects=False`, bounded streaming responses, no automatic mutation retries. Only a request-ID write/preview timeout triggers at most one fixed POST result lookup with the original tool and arguments; unresolved outcomes keep that identity, while lookup `IDENTITY_REUSED` is a definitive rejection and is re-raised unchanged. Connection failures and HTTP5xx return `BACKEND_UNAVAILABLE` without lookup; retry an uncertain write only with its original identity. Apply timeouts keep the original `change_id`; never regenerate a proposal to guess recovery.
- **Manifest/SDK boundary**: exactly the ten unique allowlisted names with dict input/output schemas; reject missing, malformed, nonlocal or unresolvable schemas before registration. References (`$ref`/`$dynamicRef`/`$recursiveRef`) are restricted to resolvable `#`/`#/...` targets. Use built-in `Draft202012Validator.check_schema` for both schemas, not just validator construction; no remote metaschema fetch. Keep SDK input validation and explicitly validate successful output before returning `CallToolResult` (the pinned SDK's fast path bypasses its usual output-schema check). Sanitize schema/library errors instead of echoing values or tracebacks.
- **Export privacy**: `database_export_service.py::AGENT_PRIVATE_TABLES` never enters an exported SQLite file: exports copy only product objects from one read-only source snapshot into a fresh private file, and the shared exclusion registry skips and DENYs these tables (§18 rule 8). Existing live-source state is untouched; imports/merges/project copies do not ingest/copy credentials, proposals, results or audit rows. Source rollback alone does not revoke a credential; explicit owner revocation remains an operator action.
- **Owner UI**: the `App.vue` settings dialog's current-project row hosts the regular-user 「Agent 授权」 entry (disabled without a selected project, absent for admins) and lazily mounts one sibling `AgentAccessDialog.vue` with a validated numeric project id; settings close, project-id change (switch/delete), logout and session expiry unmount it so in-flight responses die with the instance, while same-id metadata updates keep it open. `ProjectInfoTab.vue` hosts no agent entry. Use `useAgentAccess.js` through `useApi.js` (§3 token/session rules). Raw issued token is memory-only, masked initially, and cleared on close/project change/unmount; stale async responses cannot restore it. Clear selected proposal state on lifecycle changes. Show approval and actual execution separately, preserve stale-failure detail and wrap long digests. Pass `width="min(860px, calc(100vw - 24px))"` through the Element Plus width prop (the implementation binds `dialogWidth`); verify the real `.el-dialog` inline variable/style chain, not an unmatched scoped descendant selector.

#### 4. Validation & Error Matrix

| Condition | Observable outcome |
|-----------|--------------------|
| Wrong credential realm, revoked/expired grant or changed owner/auth_version | HTTP401 `GRANT_DENIED`; unavailable grant project can be403; no browser-token fallback or cached-result bypass |
| Read grant attempts a write, or explicit project differs from grant | HTTP403 `GRANT_DENIED`; no mutation |
| Foreign/missing resource, or corrupt cross-project forward/reverse link | Resource404; linked-data422 `VALIDATION`, including foreign codelist/unit links in form detail; no foreign projection or partial write |
| Extra keys, invalid JSON/ranges/null/OID | HTTP422 or existing400 validation; stable `VALIDATION` detail |
| DTO-valid incomplete/duplicate/cross-form reorder, or splitting a permitted inline block into too many blocks | HTTP400 `VALIDATION`; unchanged order and no operation row; the inline guard follows §15 |
| Expected/base fingerprint changed, including a real owner project-date edit | HTTP409 `STALE_STATE`; approval/apply does not advance |
| Same request ID bound to a different tool or explicit input (including omitted↔null), in dispatch or lookup | HTTP409 `IDENTITY_REUSED`; old result/design remain intact |
| Other unclassified conflict (e.g. binding the same definition twice in one form) | HTTP409 `CONFLICT`; do not mislabel it `STALE_STATE` |
| Shared proposal pending / rejected | HTTP409 `APPROVAL_REQUIRED` / `APPROVAL_REJECTED`; no apply |
| First approval/apply after proposal expiry | HTTP410 `PROPOSAL_EXPIRED`; require an explicit fresh preview, not relaxed TTL |
| Bounded complete input/projection/result exceeds its size cap | HTTP413 `LIMIT_EXCEEDED`; no silent truncation or committed partial edit |
| Rate limit | HTTP429 `RATE_LIMITED`, preserving `Retry-After` |
| Lookup extra keys / ineligible tool / invalid tool DTO / mismatched path and argument request ID | HTTP422 `VALIDATION`; foreign `project_id` remains403 `GRANT_DENIED`; old GET returns405 |
| Scoped result lookup finds no committed result | HTTP404 `UNKNOWN_OUTCOME`; absence is not proof the mutation failed |
| Lookup malformed JSON or unexpected storage failure | HTTP422 `VALIDATION` or500 `INTERNAL`, respectively, both no-store; unexpected detail stays out of the response and the exception is logged server-side |
| Adapter cannot confirm timed-out write | MCP `UNKNOWN_OUTCOME` with original request/change identity; no automatic replacement mutation |
| Manifest names/schema/ref validation fails | Refuse startup before serving any tool; safe configuration diagnostic |
| Successful-looking backend output fails schema/runtime validation | MCP `OUTPUT_INVALID`, `isError=true`; do not echo invalid data |

#### 5. Good / Base / Bad Cases

- **Good**: a current `read_write` grant adds/binds a regular field with the current fingerprint and a new request ID, reads it back, then replays the exact input. The replay returns the original result even if the design fingerprint has since advanced, provided the grant is still valid. If its response is lost, a POST lookup with that original tool/input returns the same stored envelope, not an unrelated result sharing the ID.
- **Base**: preview returns `{change_id, proposal_digest, impact, semantic_diff, expires_at}` without modifying CRF design; the owner approves that digest; `crf_apply_shared_definition_change({project_id, change_id})` applies once, and the same call replays. Owner detail then says approved **and** executed.
- **Bad**: another credential applies that proposal, a project date changes before approval/apply, or a nonclearable patch key is null. Fail without any design/approval/result side effect. Likewise, a dict-shaped `{"type":42}` schema is invalid configuration, not an acceptable manifest.

#### 6. Tests Required — Assertion Points

- Backend `test_agent_access.py`, `test_agent_tools_read.py`, `test_agent_tools_edit.py`, `test_agent_shared_changes.py`: realm/scope/current-state denial; complete read/impact; explicit-null identities; exact replay; physical rollback; savepoint preview; derived semantic/instance effects; digest/expiry/version/reference/stale enforcement; actual executed status and no-store/429 validation/error paths.
- Lookup regressions in `test_agent_tools_edit.py`: POST preserves the original envelope; different tool/input →409 `IDENTITY_REUSED` with unchanged operation count/fingerprint; body/DTO/path/scope validation; legacy GET →405. `test_operation_lookup_rejects_malformed_json` exercises the real parser→HTTPException→422/no-store path; `test_operation_lookup_logs_unexpected_failure_without_exposing_details` injects only a scoped database-connection failure and asserts generic500/no-store plus exactly one server exception log. Do not mock the handler/error formatter or leave the connection patched after the test.
- Read/edit regressions: form detail rejects foreign codelist and unit links with422 and no foreign names/codes; the generic409 maps to `CONFLICT` while explicit `STALE_STATE` survives; duplicate/cross-form/inline-splitting reorder cases assert400, original order and no operation row.
- `test_agent_access_concurrency.py`: real SQLite read/write ordering and `BEGIN IMMEDIATE` before authorization; concurrent stale or duplicate writes cannot both commit conflicting effects. `test_agent_access_exports.py`: all export forms carry no private schema/data, live source unchanged, imports/copies do not propagate agent state. `test_agent_authoring_contract.py`: frontend authoring rules and backend registry/normalization agree; maintain existing profile/ordering/inline-guard/isolation regressions.
- Adapter `test_config.py`, `test_client.py`, `test_server.py`: URL/TLS/no redirects, local-vs-remote refs, missing/duplicate tools, malformed input **and** output schemas (including nested invalid keywords), redacted diagnostics, explicit output validation, bounded streams and same-identity unknown-outcome recovery. `test_stdio_e2e.py` must run a real disposable backend + real adapter subprocess + official SDK `ClientSession`, with `BACKEND_PY` set; an SDK import alone is not E2E.
- Frontend `agentAccessWiring.test.js`, component `AgentAccessDialog.spec.js` / `AppAgentAccess.spec.js` / `ProjectInfoAgentAccess.spec.js`: real API/Element Plus mounting, lazy settings entry, parent visibility round trip, host unmount on settings close/project switch/delete/logout/session expiry, old host stays entry-free, token clear/reopen/project race/unmount, pending/approved/rejected/applied labels, digest-bound decisions, stale failures, long content and width-prop→real-dialog-style linkage. Happy-dom/source assertions do not prove browser geometry.
- Real disposable browser: owner issue/revoke and preview→approve/reject→apply/readback/replay, stale project-date rejection, close/reopen/keyboard focus, long digest wrapping and light/dark390px controls reachable (dialog366px);1280px desktop remains860px. Scroll wide tables inside their bounded container; do not confuse source tests with touch-gesture evidence. Never use production config/database/accounts or systemd8888 for acceptance.

#### 7. Wrong vs Correct

```python
# Wrong: request_id alone does not bind the original tool and explicit input.
client.get(f"/api/agent/operations/{arguments['request_id']}")

# Correct: the backend validates the original tool DTO and reuses bind_or_reject.
client.post(
    f"/api/agent/operations/{arguments['request_id']}",
    json={"tool_name": tool_name, "arguments": arguments},
)
```

```python
# Wrong: construction is lazy; {"type": 42} can survive startup.
validator = jsonschema.validators.validator_for(schema)(schema)

# Correct: reject malformed schema before registration, then build the validator.
jsonschema.Draft202012Validator.check_schema(schema)
validator = jsonschema.validators.validator_for(schema)(schema)
```

```vue
<!-- Wrong: a scoped descendant rule may not match Element Plus's real dialog root. -->
<!-- Correct: send the responsive value through its public width prop; test actual DOM linkage. -->
<el-dialog :width="dialogWidth" />
<!-- dialogWidth = 'min(860px, calc(100vw - 24px))' -->
```

**Synchronization set**: `backend/src/agent_dependencies.py`, `models/agent_access.py`, both agent routers/schemas, the six `agent_*_service.py` services, `services/field_profile_service.py`, `services/database_export_service.py`, model/router registration; `agent_bridge/{config,client,server}.py` and its pinned environment/tests; frontend `App.vue` (settings entry/host lifecycle), `AgentAccessDialog.vue`, `useAgentAccess.js` and their tests; README zh/en, adapter README, root/module context and `.claude/index.json`. The generated manifest plus backend authoring-contract / real stdio E2E tests are the shared source; do not introduce a second hand-maintained schema fixture.

---

### 17. Browser Design-Revision Preconditions

**Contract ID**: `browser-design-revision` (C4 core revision checks + RWG management identity checks; normal owner editing, not administrator history/backup)

#### 1. Scope / Trigger

Touching core form/field or identity-sensitive management writers, metadata reads/cache, conflict review/overwrite, undo/redo, online migrations or product DB exchange requires both stacks and the Agent regressions. The revision is an online invalidation marker, NOT a business CRF version, design hash, operation count or Agent fingerprint. The nineteen core writers compare the full project tag and intentionally conflict on independent dictionary/unit/visit/import changes. The additional26 management writers compare only project/incarnation after validating the full tag: ordinary same-incarnation revision drift is allowed, replacement identity is not. RWG is a prerequisite guard, not a C6 restore engine or rollout authorization.

#### 2. Signatures

- `backend/src/services/design_revision_service.py`: `initialize_design_state(engine)`, `read_design_revision(session, project_id) -> str`, `assert_design_revision(session, project_id, expected)`, `assert_design_identity(session, project_id, expected)`, `rotate_project_design_identity(session, project_id) -> None`, `invalidate_project_design(session, project_id)`; services never commit the caller's transaction. Rotation updates exactly one existing state row with a server-minted hex32 incarnation and `revision=revision+1`; it does not perform authorization or validate a C6 reviewed revision.
- Online-only SQLite `project_design_state(project_id PRIMARY KEY REFERENCES project(id) ON DELETE CASCADE, incarnation TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0)`; 32-hex incarnation and nonnegative integer revision, fixed `crf_design_v1_<table>_<insert|update|delete>` triggers. Not registered as a design column or copied into external files.
- HTTP response `X-CRF-Design-Revision` carries the opaque quoted tag `"crf-design-v1:p<project>:<incarnation>:r<revision>"`; browser write request uses that exact value as `If-Match`. Never count/increment/construct it client-side or use wildcard matching. Validate tag syntax and compare the fixed `crf-design-v1:p<project>:<incarnation>` identity (`projectDesignIdentity`); never interpret the revision suffix.
- `backend/src/design_dependencies.py`: `CORE_MUTATIONS` remains the exact nineteen-entry full-revision registry; immutable `IDENTITY_MUTATIONS` classifies26 extra routes (`profile` N01 owns its Session;25 use generic admission); `COHERENT_READS` enumerates twelve reads including POST preflight reads. `DesignRoute` is installed on projects, visits, forms, fields, codelists and units. `INVALIDATION_METADATA` is orthogonal: exactly POST `/projects/{project_id}/codelists`, `/projects/{project_id}/units`, `/forms/{form_id}/copy` (all prefixed `/api`) return actual `X-CRF-Design-Before-Revision` and after-tag; only the first two are unconditioned fresh-content creates, while whole-form copy also requires its source seed's identity precondition.
- Source-only import signatures remain `ImportService.import_forms(target_project_id, template_path, source_project_id, form_ids, field_ids=None) -> dict` and `DocxImportService.import_forms(target_project_id, file_path, form_indices) -> dict`, both using their existing caller-owned Session. No new request field, If-Match requirement, router identity handoff or retry protocol.
- `api.postWithTransitionMetadata(url, data, options = {}) -> { data, beforeRevision, revision }`: an explicitly supplied `options.revision` sends that exact If-Match and is never replaced by a pre-write GET; missing/invalid explicitly supplied values fail locally. Without that option, fresh codelist/unit creation remains unconditioned. It preserves auth/subpath/cache handling and tolerates missing transition headers as successful business output without chain evidence. Strict mutation metadata methods reject a missing returned tag as `REVISION_UNAVAILABLE`; unreadable committed responses are marked `committed`, never resubmitted automatically. `api.put/putWithMetadata` accept JSON or FormData at the same existing fetch boundary; FormData supplies its browser-generated multipart Content-Type/boundary.
- Frontend transition helpers: `isValidOwnTransition(projectId, transition)`, `recordOwnTransition(chain, projectId, transition)` and `provenOwnCandidate(chain, { fromRevision, candidateRevision })`. Dictionary-add host callback: `afterChange('add', { codelist, transition: { projectId, beforeRevision, revision }, isCurrent })`; it is awaited and returns `{ status: 'refreshed' | 'cancelled' | 'not-visible' }` (`undefined` is legacy success), or rejects a current required-read failure. This is a local component protocol, not an HTTP/MCP schema change. `isCurrent()` belongs to the originating dialog operation, not the current visible dialog alone.

| Gated writer family (all paths `/api`) | Concrete routes |
|---|---|
| Form authoring (6) | POST `/projects/{project_id}/forms`; PUT/PATCH/DELETE `/forms/{form_id}`; POST `/projects/{project_id}/forms/{batch-delete|reorder}` |
| Definition library (6) | POST `/projects/{project_id}/field-definitions`; PUT `/projects/{project_id}/field-definitions/{fd_id}`; DELETE `/field-definitions/{fd_id}`; POST `/projects/{project_id}/field-definitions/{batch-delete|reorder}`; POST `/field-definitions/{fd_id}/copy` |
| Instances/profiles/history (7) | POST `/forms/{form_id}/fields`; POST `/forms/{form_id}/field-profile`; PUT `/form-fields/{ff_id}/binding-profile`; DELETE `/form-fields/{ff_id}`; POST `/forms/{form_id}/fields/{reorder|restore-batch|batch-delete}` |

| Identity-only management family (26 total; all paths `/api`) | Concrete routes |
|---|---|
| Project profile (1, service-owned Session) | PUT `/projects/{project_id}/profile` |
| Visits (5) | PUT `/projects/{project_id}/visits/{visit_id}`; DELETE `/visits/{visit_id}`; POST `/projects/{project_id}/visits/{batch-delete|reorder}`; POST `/visits/{visit_id}/copy` |
| Visit–form relations (4) | POST/PUT/DELETE `/visits/{visit_id}/forms/{form_id:int}`; POST `/visits/{visit_id}/forms/reorder` (retain the int converter) |
| Dictionaries (6) | PUT/DELETE `/projects/{project_id}/codelists/{cl_id}`; PUT `.../{cl_id}/snapshot`; POST `.../{cl_id}/copy`; POST `/projects/{project_id}/codelists/{batch-delete|reorder}` |
| Options (5) | POST `/projects/{project_id}/codelists/{cl_id}/options`; PUT/DELETE `.../options/{opt_id}`; POST `.../options/{batch-delete|reorder}` |
| Units (4) | PUT/DELETE `/units/{unit_id}`; POST `/projects/{project_id}/units/{batch-delete|reorder}` |
| Whole-form source copy (1, also transition metadata) | POST `/forms/{form_id}/copy` |

The full tag is one quoted value, length≤160, positive project id, lowercase hex32 incarnation and decimal revision. No weak tag, wildcard, comma list or repeated If-Match header lines. Management comparison ignores only the validated revision suffix; it does not accept malformed tags or infer authority from numeric IDs. `design_identity_scope.py` resolves actual visit/unit/form/dictionary/option membership and both relation parents in the same Session, including normalized batch/snapshot member ids, before identity disclosure. Identity-only priority is authorization/resource → members → identity: a post-replacement old reorder with a changed ID set can therefore fail its existing400 member check before409 STALE_STATE; either outcome is write-free. Reorders preserve their existing duplicate/out-of-scope/incomplete400 precedence (visit-form reorder retains its own empty/full-list wording); codelist/unit batch reference409 checks only filtered own ids, while foreign/missing ids keep their existing filtering/count semantics and cannot become a reference oracle. Generic gates preserve the route's existing lifecycle behavior; no universal recycled-project404 is introduced. Fresh visits/dictionaries/units, new-project operations, container-only operations, read/export and source-only additive imports are separately classified exemptions, not permission to address arbitrary existing rows. The executable inventory currently partitions all17 router modules as9 in-domain +8 realm-excluded and all67 in-domain mutations as19 full +26 identity +22 justified exemptions; new modules/routes fail classification tests rather than silently inheriting a bypass.

#### 3. Contracts

- The original request `get_session` remains transaction owner for generic gates. Its scoped design dependency emits a real connection `BEGIN` for coherent reads or `BEGIN IMMEDIATE` for covered mutations BEFORE `get_current_user`'s first SELECT. Do not open another Session/connection after authentication or mistake SQLAlchemy logical autobegin for a SQLite snapshot. Nested resource/member loads and response validation belong to that same physical transaction; no file/network work inside the writer lock. N01 profile is the explicit exception: its service owns one authoritative Session and must not receive a second generic writer dependency.
- Profile preflight authenticates, verifies actual project access and checks identity before preparing any upload/preset bitmap, then discards that snapshot. Prepare only the new file outside the writer lock. On fresh IMMEDIATE admission, reauthenticate and reread current project/Logo/identity, apply DML, flush and freeze a validated response DTO plus matching tag before commit. Publish only on confirmed commit; delete the old Logo only afterward. Failed preparation/validation/output/storage/commit compensates only this request's new unbound file. Cleanup failure is observable; a definite refusal before any commit attempt preserves its original status/code even if cleanup leaves an unbound residue. Uncertain commit retains possibly bound files rather than claiming disk-atomic rollback.
- Reauthorize current JWT username/auth_version, actual resource/project ownership and, for the nineteen protected writers, `deleted_at IS NULL` under the lock before checking state. Global owner helpers and unrelated management behavior are not widened. Authorization/resource errors precede state disclosure; no tag is returned on failed attempts.
- Successful covered responses carry the tag staged before commit and published only after successful dependency teardown (or N01 service commit), including DELETE form/definition/instance and field reorder HTTP204. The three transition-metadata POSTs capture the actual before-tag after authorization/precondition and before business mutation/order self-heal, read the after-tag after flush/output validation, and publish both only after the same transaction commits. Failed authorization, precondition, validation, business logic, serialization, storage or commit publishes neither tag and rolls back all revision effects. Preserve success bodies/statuses; no new response-body field. `Cache-Control: no-store` on metadata success and coded precondition failures; same-origin/subpath deployment needs no unused CORS changes.
- Limited error-order compatibility delta on the three metadata-only routes: scope authorization runs before body-schema validation. Dictionary/unit creation with inaccessible/missing scope and an invalid body returns 403/404 before 422; authorized owner body/business validation is unchanged. Whole-form copy has no body schema; foreign/missing form returns 403/404. Malformed scope ids return 422 `资源编号必须为整数`, without metadata. These routes retain their prior owner-visible recycled-project behavior; the nineteen strict writers still reject recycled projects. Do not widen global ownership helpers or unrelated management routes.
- Coherent reads: project detail, visits, visit-form matrix, forms, field definitions, form fields, form/definition references, both batch-reference POST reads, codelists (with options) and units. GET `/projects` stays untagged: one tag cannot describe several projects. POST reference reads do not require If-Match or invalidate state. Core multi-read editable projections still require identical full tags and bounded re-read failure preserves input. Management commands combining projections require matching project/incarnation, not equal revision counters; every body/tag pair must nevertheless originate in one response.
- Triggers cover `project`, `form`, `field_definition`, `form_field`, legacy `field`, `codelist`, `codelist_option`, `unit`, `visit`, `visit_form`, old/new membership and referenced parent project scopes; BEFORE DELETE retains cascade parent lookup. Timestamp-only/exact same-value updates, owner/recycle/auth and private bookkeeping do not invalidate. Two-phase reorders may advance more than once even if their final order is unchanged. Agent simulated design mutations in rolled-back savepoints also roll back revision effects; approval/credential/result/audit-only work does not advance state. Agent wire/fingerprint/replay ordering/caps are unchanged.
- `init_db()` conservatively advances existing counters before suspending triggers for canonical upgrades/normalization, then installs idempotently at the end. Form-field rebuild removes/reinstalls fixed triggers in its transaction; do not leave other tables' triggers pointing at a temporarily absent table. Existing-project initialization never resets counters; hard-deleted/recreated project IDs get a new incarnation.
- All three product DB export variants never copy the fixed revision triggers or `project_design_state`: the product-only copy (§18 rule 8) skips and DENYs them before any pruning/VACUUM. Never alter the live source. Explicit graph import/merge/clone ignores source online state/schema and creates fresh target state; external templates remain query-only, migration-free and compatible without this table. Administrator full-system backup/recovery is a separate future boundary, not this product-export exclusion.
- Source-only template/Word imports are exempt from browser If-Match, not from transactional target resolution. Before the first target-library cache SELECT, use the existing Session connection: when `conn.connection.driver_connection.in_transaction` is false, execute physical `BEGIN IMMEDIATE`; SQLAlchemy logical begin alone is insufficient. Keep target resolution and imported DML in that caller-owned transaction. Reuse an existing physical caller transaction without nested BEGIN, service commit/rollback/savepoint, admission-time flush, expire/expunge/refresh or retry; retain existing business flush calls. A flushed caller writer already owns admission, but an explicit DEFERRED read snapshot is not necessarily a writer: if another WAL connection has committed, its write upgrade must fail without partial/misbound import and leave rollback to the caller. Existing admission-time auth/owner checks are unchanged, not newly lock-internal.
- Word `parse_full` runs once before admission; keep the empty-selection return outside. After admission and before target caches, column-select current `Project.db_type` rather than reuse the cached Project object. A missing project or changed effective `allows_multiselect` policy raises `ValueError("目标项目设置已变化，本次未导入任何内容；请重新上传并预览后再导入")`; retain existing HTTP400 `导入失败: …` and `finally` upload cleanup, requiring explicit reupload. Never reparse under the writer or auto-retry. Template path/schema probes and source-session opening stay outside; subsequent template-source reads may hold the database-wide writer as explicitly accepted. Other saves can wait up to existing `busy_timeout=5000` and fail; this is NOT a five-second bound on import lock duration. Busy admission retains existing generic500 handling with no imported writes; production/max-size lock timing is unmeasured.
- Management seed ownership (`designWriteSeed.js`): clone paired response data and bind its complete tag as a non-enumerable local Symbol; it never enters JSON/request DTOs. Freeze the actual editor/card/selected row or collection/source object at opening, capture selection before confirmation and capture drag/ordinal context at start, not drop/commit. Parent-list refresh, a409 followed by refresh, or a same-id replacement cannot relabel the old buffer. Missing/mixed identity refuses locally without mutation; only explicit reload/reopen of actual fresh data replaces authority. Use seeded visit and form objects together for relation commands; never look up a newly labeled row by an old selected id at submission. Seed shared dictionary edit from the opening prop and whole-form copy from its displayed forms snapshot; create-mode exemptions must not advance unrelated drafts.
- ProjectInfo drafts come from one GET `/projects/{id}` body/tag, never an App list object plus another response's tag. Same-id parent updates preserve the draft. Explicit `重新载入资料` confirms replacement of metadata/Logo input; a committed-but-unreadable response blocks repeat saves until that reload. Late metadata/Logo input is not cleared or granted a response tag by an older completion; pending original/preset Logo reads cannot replace a newer chosen preview. Auth/project A→B→A/disposal cancels installation/emit/feedback. Busy release checks request ownership separately from auth-current publication so a departed auth response cannot permanently disable a still-owned component.
- Management list publication is project/auth/component-bound; option add/delete/batch-delete still refresh/broadcast after their modal closes/reopens or dictionary selection changes, without closing/resetting another modal or stealing selection. Editor reselection also checks original editor generation and unchanged input. A superseded load returning false never reseeds from the previous list. Ordering contexts separate `isCurrent()` (surviving project/auth/component lifetime) from `isProjectionCurrent()` (captured installed projection and nested-list selection): check the latter before optimistic mutation and rollback, but do not suppress an already-committed order's project-current follow-up read just because another list was installed. A stale ordinal start/commit closes only its owned input and visibly refuses; a stale drop writes nothing and repaints the current table through the opt-in `tableKey` binding, destroying Sortable before changing that key. No hand-written DOM move or tag refresh. An old rejected command cannot roll back a newer graph, claim that graph was restored or close a newly opened ordinal editor; blur ends only the input session, not failure handling for an already-sent command. Identity/missing-state failures explain possible replacement and explicit reload. These local generations are not tag arithmetic or server identity.
- Visits whole-load and independent matrix reads both reserve matrix-read generations at request start. An older whole-load may install its still-current visits/forms but must not overwrite a matrix whose newer read has begun, regardless of response delivery order. Keep the installed matrix-projection generation separate for reorder rollback; never attach an older matrix's tag to the newer body. Shared-dictionary committed-but-unreadable saves retain the draft and explicitly report already-submitted/results-to-check, not failed/unfinished saving; no automatic mutation retry or host reseeding.
- Browser commands retain their loaded baseline and local intent. Do not use an unrelated successful load/write to bless an older open buffer; do not auto-fetch a fresh token before writing or automatically retry a mutation. On core conflict, fetch latest authorized state separately, display base/local/latest and current reference impact, and require explicit confirmation against precisely reviewed state. Third writes re-conflict; deletion, rebind, incarnation change or graph replacement must not redirect old commands/undo. Rejected/cancelled attempts are write-free/history-free; accepted overwrite history uses actual coherent pre-commit before-images. Management identity rejection has an explicit fresh-data path, not a cross-incarnation reviewed overwrite.
- Stale history (user decision 2026-11-15): once the revision changed, an old undo/redo closure is never replayed, even after review. The review shows the latest state; the user must explicitly reload the design (`designer-reload-context`), which clears the in-memory history only after a complete coherent read. C4 adds NO persistent per-entity identity (user decision 2026-11-15): a same-project delete-and-recreate that reuses ID/OID/binding is indistinguishable, so ordinary overwrite relies on the latest-state review plus explicit confirmation, while a different project incarnation is always refused without a dialog.
- Coherent read results are independent clones; hosts may mutate them optimistically without altering a cached body that is still paired with an older tag.
- Own-write continuity (`designRevision.js`: `createOwnDesignChain`, `applyOwnDesignWrite`, `advanceOwnSnapshot`, `upgradeOwnBaseline`; wired in `FormDesignerTab.vue`, `FieldsTab.vue`, `VisitFormPreviewDialog.vue`): a host never adopts an unseen external revision. Every accepted strict write records `accepted.baselineRevision → accepted.revision` (the tag actually accepted, including the reviewed tag). A loaded snapshot advances only from that exact baseline with an exactly derivable effect (form PUT/PATCH merges returned `FormResponse`; single delete shifts later rows −1, batch delete compacts 1..n, full-membership reorder writes 1..n; field/definition commands leave a forms-only snapshot unchanged). Unknown effects (e.g. NULL-order self-heal) keep the old snapshot. Frozen editor/history baselines upgrade only to same-project/form host snapshots reachable along that host's bounded own chain. Reviewed acceptance links only reviewed→new, never old→reviewed; drag/reorder hosts reload.
- Management continuity: validate complete before/after tags for the same project/incarnation with unequal values, then record only the acknowledged edge. A coherent post-write candidate must equal the acknowledged after-tag AND be reachable from the old host baseline through proven own edges before installation. Apply this gate to host/default command snapshots as well as frozen editors/history; a matching latest tag alone cannot authorize an older canvas. Stage the candidate before assigning rows/baselines; preserve dirty buffers, drafts and optimistic/busy state. External changes before the management write, between commit and candidate read, or between review and confirmation cannot be bridged. Missing/malformed/foreign/unchanged metadata yields no edge: preserve successful business feedback and conservative later review, never fabricate a tag or repeat the POST.
- Divergent projections (`FormDesignerTab.vue::adoptOwnTransition`): read candidates with `cached: false` and prove `fieldsDesignSnapshot` and `formsDesignSnapshot` independently before advancing either. Field loading may have observed an external change while nonselected form rows still belong to an older forms tag. A proof from `(fields || forms).revision` cannot authorize both; a still-displayed stale forms list keeps its original tag and its commands must review. Do not compare numeric suffixes or replace dirty buffers.
- Copy visibility (`copyForm`): after the committed POST, invalidate `/api/projects/{projectId}/forms` before rejecting a departed UI lifetime. List/result lifetime captures project id, `designerProjectTicket`, auth generation and disposal; the ticket advances in the existing project watcher before any await. Ordinary form switches do not cancel list completion, but project A→B→A does. Exact candidate adoption still requires the originating form id/selection session and existing busy guards; pass the project predicate into adoption and recheck both lifetimes after it. If adoption is unavailable, cancelled or no longer selection-current, perform one fresh forms-only coherent fallback while the project lifetime survives. Capture `formsDesignSnapshot.value`, `latestOwnAcceptedRevision` and `designSession.accepted()` immediately BEFORE that fallback, AFTER adoption ends/skips; only newer changes during the read supersede it. Publish `forms.value` and `formsDesignSnapshot` together, preserve the current selected object, and never switch selection, reload fields, reset editors/drafts, broadcast refresh or clear history just to show a copy. Frozen field/editor/history authority remains conservative across unproven external/legacy gaps. With a valid returned copy id, choose `复制成功` exactly once only if that id is in the actual current paired list, including a newer list that superseded the candidate. Otherwise preserve the newer state and report `表单已复制，但当前列表尚未显示新表单，请刷新后核对，勿重复提交`. An actual failed fallback separately reports `表单已复制，但列表刷新失败，请刷新后核对，勿重复提交`. Departed project/auth/disposal lifetimes suppress late list/completion feedback. A list refresh is not transition proof; no duplicate POST, tag arithmetic or cross-selection edge migration is added. The id-absent compatibility branch does not establish list membership; generic unreadable-success-body handling remains separate backlog.
- Explicit designer reload (`reloadDesignerContext`): after the existing leave/confirmation guards and a complete context-current coherent read, install the entire `snapshot.data.forms` together with `formsDesignSnapshot`. Call `syncSelectionAfterFormsRefresh()` to merge the selected form onto the same selected object and map that reference back into the new list; do not merely `mergeFormIntoState(selected)` while advancing a full-list tag. The displayed nonselected names/domains and list membership must come from that same snapshot, including externally deleted rows disappearing. Preserve existing field/auxiliary installation, selected-input resynchronization, missing-selected-target refusal, and history clearing only after successful reload. A subsequent external write still requires review; pre-existing frozen buffers/history receive no new cross-gap authorization. The original stale-row overwrite was reproduced RED-first; these local reload guards do not change backend/wire contracts. **Late-input guard (`captureDesignerReloadInput`):** after explicit leave/reload confirmation, capture raw form/field models, field id/edit generation, draft presence and custom background/text-color buffers. If the existing preserveEditor discard cleared a selected persisted field baseline, rehydrate that field through `selectField` immediately after the leave/context checks and BEFORE showing the reload confirmation. Cancel/close must restore the displayed persisted field and its original paired baseline, with no design reread, write, new tag or history clearing from this cancellation step. New input then remains saveable and external gaps still review. The raw-input capture remains after accepted confirmation; clean complete reload still installs normally and clears history only on success. Compare again after the coherent read and before ANY installation/reset/history clear. On change, report `重新载入未应用：读取期间编辑内容已变化，当前输入和撤销记录已保留` and return without installing data/tags or clearing history; later saves keep their original baseline and review external gaps. Do not rely only on normalized dirty flags, which can be false after discard. Four RED-first component witnesses and isolated held-delivery browser checks cover form input, clean/discarded field input and new drafts. **Supersession/busy guard:** at read start also capture both fields/forms snapshot identities, latest own accepted tag, accepted-receipt identity and auth generation. On a successfully returned candidate, recheck project/form/selection/auth/disposal lifetime BEFORE the raw-input warning, so a departed lifetime cancels silently even when input changed. Then compare raw input and all freshness signals and recheck history replay, reorder, draft-save, field-save and membership busy state immediately before installation. A superseded/busy candidate reports `重新载入未应用：读取期间本页有新操作或仍在进行的操作，当前显示和撤销记录已保留`, preserves current display/baselines/history and does not cancel an in-flight writer. No await may separate these checks from installation/reset/history clearing. A pending optimistic reorder may accept its old tag, so a later409 is not a substitute for the busy check. Clean unsuperseded reload still installs normally; this is not a global lock, tag ordering or a general freshness repair for every loader. The always-incrementing fixture cannot isolate equal-tag receipt identity; label that comparison defensive rather than a separately proven RED.
- Explicit reload residuals (independent static review, not new repair authority): overlapping confirmed reloads may conservatively reject a later result because an earlier installation increments editor generation, yielding redundant/misleading content-changed feedback without data loss. The formerly pre-existing field-discard → cancel reload-confirmation empty-baseline path was separately reproduced and repaired by moving the same local rehydration before confirmation; `RELOAD-CANCEL：` covers cancellation and confirmed clean reload without late input. Raw-color-only/identity-only rejection remains a test gap; actual undo after supersession/busy rejection has dedicated witnesses. Unfinished IME composition behavior is an unverified hypothesis, not a confirmed defect or a model-input guarantee. These residuals do not waive the guard or authorize automatic fixes.
- Notes-only clean synchronization after reviewed success (`FormDesignerTab.vue::synchronizeCleanEditorsAfterReviewedNotes`): coherently refresh clean editor values together with their displayed baseline; leave dirty form/field/quick-edit buffers, drafts, frozen baselines and old history untouched. Check context and clean state before and after the read. Capture both `fieldsDesignSnapshot` and `formsDesignSnapshot.value` identities at read start; a newer installed coherent read (explicit reload or refresh), a newer own write, auth/project/form/selection change or disposal invalidates the older candidate. Never compare revision numbers to decide freshness. Other reviewed-save paths are not implicitly granted this synchronization behavior.
- Originating-operation lifetime: dictionary parents compose the child's `isCurrent()` with their own editor/project/form/selection/auth/disposal checks, pass the composed predicate through every candidate read and recheck before assignment/rebinding. Closing/reopening a child during a post-commit GET cannot bind its old codelist, replace newer input, advance a baseline or close/toast a new dialog session. FieldsTab's missing/invalid-metadata `load({ isCurrent })` fallback also checks auth, disposal and load generation before installing the complete snapshot. Cancellation is not a failed business write and must not trigger a duplicate POST.
- Dictionary-add outcomes: parsed POST success commits that originating session and invalidates its original-project dictionary/definition caches even after UI departure. Both parents propagate actual candidate/fallback read failures through codelist-add-only policies; defer foreign-gap notices until all needed reads succeed and the created id is verified. The child gives one already-created/refresh-failed terminal warning for a current failed read, or a distinct not-visible warning without binding an absent id; neither is creation failure or permission to repeat the POST. Genuine POST failure retains original input. Cancelled/departed outcomes suppress late feedback and never finalize or unlock a newer session. Commitment and busy ownership must survive overlapping add/add and closed/reopened edit/add deliveries; ordinary current edit behavior and default unit/copy policies are unchanged. Read-only list activation uses App's local UI context counter and guarded CodelistsTab reads, never a global add broadcast or authority to advance editor/history baselines.
- Ordinary same-incarnation dictionary snapshot edits retain host refresh/broadcast compatibility (the snapshot endpoint has an identity gate, not core full-revision review). A component-local pending-save key `projectId:codelistId` prevents a same-target edit close/reopen from submitting a stale reseeded full snapshot while references/PUT are pending; that committed completion still calls the host save callback, closes the stale-seeded modal and reports success. Another-target/mode reopened session remains isolated. Capture submitted name/options and description before the first await, never read a reseeded live description for the pending payload. This is local ownership, not server locking or a new revision proof.
- Queued aCRF drags carry their own project/baseline and are flushed once on form/project switch, dialog close or unmount (`detached` writes); conflict review is offered only while the host still shows that form, otherwise the write is refused (`DETACHED_STALE`) with a message. Discarding in review or any non-conflict failure keeps the pre-C4 toast + reload of the saved position; nothing is retried automatically.
- The conflict dialog cancel label states what happens: editors `保留我的输入`; drag/reorder hosts `放弃本次拖动` / `放弃本次排序` (their local order/position is restored from the saved state). Closing the dialog (`close`) is a cancellation, never an error toast.
- Minimal compound undo reuses binding-profile: `definition_operation.update_shared` + `binding.keep` + `instance.delete`; target must equal original binding. Reject creation/changed-binding combinations. Restore and delete/compact are atomic; a restored preexisting definition (including an unplaced label) survives unless explicit original-binding `cleanup_definition_id` applies. Plain `none + delete` retains normal orphan-label cleanup. No generic replay DSL or Agent force flag.
- C6 handoff (the caller is C6 restore apply, §18 "C6 S3b-2b Restore Apply"; RWG itself implements no caller): choose exclusive `project_history_removal` admission at the route, never nest it inside an already-held shared archive lease; discard preflight state and reauthorize current admin in a fresh physical IMMEDIATE transaction. Current full-revision/review binding, actual protected pre-state, graph replacement/validation, private proposal treatment and receipt must share that transaction. Preserve the Project row and counter monotonicity; never restore online state from the snapshot. Call `rotate_project_design_identity(session, project_id)` after final validation and before the one commit, even for empty/no-op replacement. The helper atomically mints a fresh incarnation and increments the existing counter exactly once; triggers may additionally increment for graph DML. Rollback restores both graph and online state. Counter-only `invalidate_project_design` is NOT replacement safety. History/status/review bookkeeping calls neither primitive. Return the new complete tag only in the committed C6 receipt; caches/history change only after accepted success. Management-first invalidates an earlier full C6 review; rotation-first rejects old management seeds. The unconditional helper alone is not a review check. C8 DB rewind additionally needs external auth/recovery generation; no system restore is implemented here.
- C6 trigger suspension (S3b-2b, §18 "C6 S3b-2b Restore Apply"): the restore apply is the only caller outside `init_db` that may drop the fixed triggers.
  - Inside its one `BEGIN IMMEDIATE`, after every pre-DML check, `suspend_design_triggers(conn)` drops all 30 with a plain `DROP TRIGGER` (no `IF EXISTS`), so a missing trigger fails and rolls back.
  - After the graph proof, `reinstall_design_triggers(conn)` restores them, and the byte-exact inventory must give the reviewed contract digest again (else 500 `RESTORE_SCHEMA_UNSUPPORTED`). Only then does it call `rotate_project_design_identity`.
  - Graph DML therefore never advances the counter: a committed restore leaves a fresh incarnation and exactly revision+1, even for a no-op graph. Every failure rolls back the DDL together with the graph.
- Compatibility: old clients missing state fail428 on nineteen core and26 identity writers, not a silent bypass; there is no accept-missing window. Inventory external callers and ship paired backend/frontend/dist/desktop artifacts before separately authorized rollout. New code/tests do not authorize a main build, service restart, deployment or real-project rotation. Code-only rollback does not retain these protections; never reset counters/incarnations to revive old pages or drop online/private state without separately authorized recoverable protection.

#### 4. Validation & Error Matrix

| Condition | Result |
|---|---|
| Missing If-Match on covered write after authorization/resource/member checks pass | 428 `{detail, code: PRECONDITION_REQUIRED}`, no mutation/new tag |
| Different/malformed/wildcard/weak/list/repeated-header/foreign project tag after those checks pass | 409 `{detail, code: STALE_STATE}`, no mutation/new tag |
| Management same project/incarnation, older valid revision | Accepted subject to current authorization/domain validation; full supplied tag still sent |
| Management old incarnation or mixed visit/form seed identities | Server409 / local TARGET_CHANGED; retain input, no automatic refresh/retry |
| Profile missing/foreign/old identity at preflight | Refuse before preparing any new file; old binding/file unchanged |
| Profile failure after new file preparation / uncertain commit | Roll back design and compensate only new unbound file / preserve possibly committed file and report uncertainty |
| Another owner, invalidated login, missing/recycled protected project | Existing 403/401/404 before precondition disclosure |
| Competing core full-revision writes from one state | At most one conflicting commit; loser is stale, not last-write-wins; identity-only management writes do not compare the revision counter |
| Failed business/output/storage validation | Entire command/revision rolls back; preserve original domain error semantics |
| Third write after review | New conflict; no automatic overwrite/retry |
| Sequential own writes on one page (no external change) | Next write continues from the own accepted tag via the own chain; no review |
| Own quick-add dictionary/unit or whole-form copy, complete valid pair + exact reachable candidate | Continue protected saves without a false review; dictionary/unit creation is unconditioned, whole-form copy additionally sends its frozen source tag |
| Dictionary creation committed, current required candidate/fallback read fails | Original add modal reaches a non-resubmittable terminal state; one already-created/refresh-failed warning, no host duplicate error/success or POST retry |
| Same-target edit modal closes/reopens during references GET or snapshot PUT | Stale seed stays non-submittable; original submitted description/name/options survive, committed edit retains host refresh/broadcast and closes that stale seed; another-target/mode ownership stays isolated |
| Dictionary read succeeds but created id is absent / operation departs | Distinct not-visible warning without binding / silent cancellation without newer-session effects; original cache invalidation remains |
| Missing/malformed transition pair, external gap, mismatched candidate or departed operation | No unsafe snapshot/baseline adoption; committed management result is not retried; later protected writes remain conservative |
| Metadata-only creation: inaccessible/missing scope + invalid body | 403/404 before body 422; owner validation unchanged; malformed scope id uses scope 422; failures expose neither tag |
| Reviewed notes + clean editor / dirty editor | Coherent clean value+baseline sync / preserve original dirty input+baseline and require its own review |
| Older notes candidate after a newer installed reload | Ignore older candidate without reverting displayed rows, names or baselines |
| Field snapshot ahead of still-displayed forms, then quick unit/dictionary add | Prove projections separately; old form-list edit/delete cannot borrow the field tag to skip review |
| Warm cache with unselected/nonselected copy, or after-only/malformed metadata; originating context unchanged | Committed copy appears after a fresh paired form-list read; dirty field/history baselines remain conservative |
| Selection changes while copy POST or follow-up read is pending | Surviving project/auth/component lifetime permits paired list/result completion; adoption remains selection-bound, current input/draft/history stay untouched and no selection switch or duplicate POST occurs |
| Copy project A→B→A, auth change or disposal before completion | Old project ticket/lifetime suppresses late list/completion effects; original cache is invalidated after committed POST; legitimate new-project loads are independent |
| Copy fallback superseded during its read | Keep newer paired list; success requires returned copy id in that actual list, otherwise already-copied/not-visible warning; actual read failure has its separate refresh-failed warning |
| Designer toolbar reload followed by editing another externally changed form | Complete list data/tag replaced together, selected object/selection retained; save uses refreshed name/domain; deleted nonselected rows disappear |
| External write after completed toolbar reload | Save still reviews; Cancel retains local input and writes nothing |
| New form/field input, editor identity or draft changes while toolbar reload is pending | Warn and discard the result before any installation/reset/history clear; keep input, old baselines and undo history; subsequent external-state save reviews |
| Explicitly discarded field edit followed by new input during reload | Rehydrate the original persisted field baseline before confirmation/reading; retain new late input and keep Save enabled if the reload result is rejected |
| Explicitly discard a persisted field edit, then cancel/close reload confirmation | Restore displayed persisted values and the original paired baseline without new design reads/writes/history clear; new input can save and external state still requires409review |
| Explicitly discard then confirm reload without late input | Complete fresh paired installation, normal field-editor reset and history clearing; a subsequent own edit/save succeeds |
| Own save or newer snapshot supersedes reload with unchanged input | Reject candidate before any assignment/reset/history clear, warn truthfully and retain newer display/paired state/history |
| Optimistic reorder or other listed editing operation still busy when reload arrives | Reject without rolling back/cancelling the writer; displayed optimistic state survives and final write/history may complete normally |
| Auth/lifetime departs while reload read is pending, including changed input | Successful candidate is cancelled before input-change warnings or installation; no cross-session completion feedback |
| Successful copy followed by unreadable list | Report already-copied/refresh-failed outcome; no duplicate POST |
| Definition copy vs whole-form copy | Definition copy remains full-revision gated; whole-form copy is identity-gated and also returns transition metadata |
| Agent design write / rolled-back preview / bookkeeping | Invalidate / no persisted revision effect / unchanged respectively |
| Product export/import/clone | No online schema in export; no imported counter/trigger identity; live source unchanged |
| Source-only import versus a concurrent replacement | Admission precedes cached target IDs; resolve/write against one admitted graph, or refuse without partial import; no If-Match bypass for client-supplied target rows |
| Word effective multiselect policy changes during parsing / project disappears | Existing400 `导入失败: 目标项目设置已变化，本次未导入任何内容；请重新上传并预览后再导入`; zero imported graph, upload cleanup and explicit reupload |
| Existing flushed caller writer / stale DEFERRED read snapshot | Reuse the writer and preserve outer rollback / fail write upgrade after a competing WAL commit; no nested BEGIN, self-commit, automatic retry or partial binding |
| Import admission cannot obtain the writer | Existing generic500; no import mutation; misleading file-oriented error wording remains a known limitation, not a new success/retry path |

#### 5. Good / Base / Bad Cases

Good: own dictionary/unit add or whole-form copy with verified transition/candidate continues into a protected save; an external gap still prompts review. A reviewed notes save refreshes a clean pane but preserves a dirty pane for its own review. Base: ordinary writes use the tag paired with editable data and advance only along proven own edges. Bad: attach a fresh tag to old input, install a detached candidate solely because it is newest, bless reviewed data into an older snapshot, fabricate an edge from incomplete metadata, accept a closed/reopened operation's late GET, let an older notes read undo a newer reload, replay stale history, re-queue a discarded drag, or strip the online table without its triggers. For source-only imports, good/base behavior resolves current libraries under the caller-owned writer; bad behavior caches target IDs before physical admission, reuses an ORM-cached parsing policy after admission, or commits/discards caller work to obtain a new transaction.

#### 6. Tests Required — Assertion Points

- `backend/tests/test_design_revision.py`: raw-client file/WAL/two-connection stale sequential and parallel writes, BEGIN before user SELECT, body/tag interleaving, missing/third-state errors, invalid compound rollback and existing label before-image preservation.
- `test_design_revision_boundary.py`: exact nineteen registry matrix, all four 204 metadata responses, read-only preflight POSTs, ownership/auth/recycle no-disclosure, business rollback, Agent/browser mixed writes and original result/fingerprint replay.
- `test_design_revision_storage.py`: idempotence, all design-table families, old/new parent moves, timestamps/no-ops/bookkeeping, savepoint rollback, replacement monotonicity, reused project identity, startup/rebuild and three private-safe export variants. Preserve Agent/access, profile/restore, inline/reference, ordering, import/copy and C1 regressions.
- `backend/tests/test_design_revision_transition.py`: exactly three transition-metadata routes, copy's additional identity precondition and unchanged nineteen core full-revision writers; physical BEGIN IMMEDIATE before auth, actual before/after values with an external write, no metadata on invalid/revoked auth, scope/body error precedence, owner/recycled compatibility, and complete rollback/no headers on storage, output-validation and commit failures. An unrelated management write must not gain transition metadata.
- RWG backend witnesses: `test_design_identity.py`, `test_restore_write_guard.py`, `test_restore_writer_inventory.py` cover the exact26 registry, all tag/header negatives, same-incarnation positives, actual resource/membership/normalized-id checks, twelve coherent reads and the complete router/module partition. `test_restore_write_profile.py` covers required preflight, one Session, file/commit/output/compensation/uncertain outcomes and paired immutable response/tag. `test_restore_write_races.py` / `test_restore_write_history.py` require real file/WAL/two-connection ordering, role/auth/lifecycle rechecks, rollback, reused IDs and C2 lease/publication truthfulness. `test_restore_write_imports.py` / `test_restore_write_import_races.py` must independently establish nonempty-target preservation and semantic current-library resolution across a real file/WAL/two-connection replacement window; preserve original unit/dictionary binding assertions and no-rotation controls, not status-only substitutes. Assert physical admission before target caches and before any import DML; Word parsing admits a separate writer and runs once; both effective-policy change directions refuse with exact400, zero imported graph, retained competing change and original upload cleanup. Inject a post-first-DML failure and verify whole-command rollback/released writer; prove existing flushed caller-writer rollback and stale explicit-DEFERRED-snapshot upgrade refusal without partial/misbound rows or auto retry. A static inventory, transaction flag alone or ordinary append-only test is insufficient.
- RWG frontend witnesses: `useApiRestoreWriteGuard.test.js` tests FormData at the existing PUT boundary, original If-Match, JSON compatibility, local missing refusal, auth/401/cache/committed outcomes and copy's optional-transition transport. `DesignWriteSeed.spec.js`, `ManagementReorderSeed.spec.js`, `ManagementRestoreGuard.spec.js`, `DesignerRestoreSeeds.spec.js`, `VisitAndDictionaryRestoreGuard.spec.js` assert old buffer+old tag after409/parent refresh, explicit reload/reopen, mixed/missing seed refusal, same-incarnation drift success, real card/drag/ordinal/batch/matrix/source controls, late input/Logo and auth/disposal/superseded-publication guards. Keep the existing core/deferred/notes/F1 regressions and fixed loaded-state fixtures; no write-time fixture refresh or runner/warning/clock-gate weakening. These API/component witnesses are not a real C6 restore or browser journey.
- Legacy business tests may use `tests/editor_client.py`: seed actor state once, advance only acknowledged own writes, explicitly reload after external seed changes; never silently refresh/retry per write. Protocol/concurrency tests use `raw_client`. A 409 business test must not pass because it accidentally hit STALE_STATE first.
- Frontend API/unit/component tests and real DevTools evidence must independently establish input retention, cache body/tag pairing, cancel/confirmed overwrite/third write, actual-before-image undo, atomic composite replay, annotations/notes, OID/domain/inline/reference guards and session/project late-response safety. `frontend/tests/component/CoreEditorConflict.spec.js` drives real `useApi.js` against `designServerFixture.js` (scripted fetch with real response headers; it never hands out a newer tag automatically) for frozen baselines, incarnation refusal, explicit overwrite, second review, before-image undo, stale-history non-replay, committed-but-unreadable undo/draft, own consecutive annotation drags, detached close, and cancel/close-is-not-an-error paths; its own-write block covers notes→drag, notes→form props, two form-prop saves, form props→field props, field reorder→form props, field save→form save→undo, FieldsTab ordinal reorder/copy→save, external changes after own writes still reviewed, and reviewed designer/visits drags reloading. `frontend/tests/designRevision.test.js` covers chain reachability/bounds, exact versus unknown effects, exact-tag-only advance (no reviewed blessing) and baseline upgrade. Source/happy-dom tests are not real-browser evidence.

Transition/lifecycle regression witnesses: `frontend/tests/useApiTransition.test.js` preserves opt-in/legacy/strict transport semantics; `FieldsTabTransitionBranches.spec.js` and `CoreEditorConflict.spec.js` cover exact candidates, dirty/default-host baselines, external gaps and all three own management sequences. `DeferredResponseIdentity.spec.js` / `DeferredResponseIdentityT5.spec.js` defer real scripted-fetch responses across child close/reopen, auth/editor/session changes, disposal and A→B→A, including missing/malformed metadata fallback. `NotesSyncFreshness.spec.js` rejects older notes candidates after a newer own write or coherent explicit/refresh reload. `CoreEditorConflict.spec.js` HIGH-1/HIGH-2 witnesses cover divergent form/field projections with both unit/dictionary add, warm-cache nonselected/no-selection copy, legacy after-only/malformed pairs, external interleaving with retained dirty input and committed-copy refresh failure. `designServerFixture.js` copies the requested form id rather than only form 7, retaining legacy after-only responses. The same spec's `RELOAD：` block uses a selected second form and unselected form7 to prove actual pre-fix stale name/domain overwrite, removal of externally deleted rows, preserved selection and renewed review after a later external write. Its `RELOAD-INPUT：` block holds five real scripted-fetch responses and verifies late form name/domain, clean or explicitly discarded field input and new drafts survive rejected installation; history/Save eligibility remain, snapshots stay old and subsequent saves review. `RELOAD-CANCEL：` verifies discard→cancel restores displayed persisted field/baseline without design GETs or mutations, new input saves through the actual own-write path and an external-gap409review cancels without overwrite. Its pre-fix passing discard→confirm/no-late-input counterexample reselects the field after normal editor reset to verify fresh installed values, cleared history and subsequent save. Browser acceptance separately exercises two real editing sessions, desktop/narrow conflict controls and own undo; happy-dom is not geometry evidence.

Dictionary follow-up assertion points: `CodelistQuickEditDialog.spec.js` drives real modal ownership for committed/read-failed/not-visible versus true POST failure, overlapping add/add, closed/reopened edit/add and fixed-edit same-target reopen with held references/PUT; the held-reference payload asserts the original submitted description after reseeding. The optional-description/options display case locally mocks references GET and snapshot PUT and asserts intended successful save, so unresolved network errors cannot leak into the next case. Both host suites verify candidate/coherent-fallback/dictionary-only failures have one feedback owner and no unverified binding. `CodelistsTabBehavior.spec.js` pairs a real quick-add producer with the retained list, selection retention, context/generation/auth/disposal guards and no post-disposal GET. `AppWorkspaceBehavior.spec.js` proves active/context forwarding and real same-batch project ABA; tab counting is per-hop, not a same-batch-tab witness. Preserve R2a's four held reads/auth departure/no late install and its deferred/cancelled no-feedback assertion. Component results are not live-browser evidence.

Two-risk acceptance assertions in `CoreEditorConflict.spec.js`: hold toolbar reads across an accepted write or pending reorder, preserve display/history and actually undo before replacement history; auth plus changed input must cancel before warnings. For copy, distinguish list publication from selection reads, deliver project/form A→B→A in the required order, retain current dirty form/field/draft and new-selection history, and exercise fallback-start capture plus success/not-visible/read-failure outcomes with one POST. Test-local wrappers must preserve the server precondition/failure boundary rather than hand the client an automatically refreshed write tag; an identical visible row or a later own-chain-upgraded save alone does not prove stale-install rejection. Runtime evidence and remaining witness limits are tracked in task reports, not inferred from a case name or total test count.

#### 7. Wrong vs Correct

```python
# Wrong: auth read already happened, then check state on a second connection.
current = get_latest_tag(other_session, project_id)
apply_edit(request_session, data)

# Correct: the same physical writer transaction covers auth, check and edit.
conn.exec_driver_sql("BEGIN IMMEDIATE")
# Reauthorize within its Session, assert_design_revision(...), validate/flush,
# stage committed metadata, then commit; failure publishes neither data nor tag.

# Wrong for source-only import: cache target IDs before physical writer admission.
# Correct: Word parsing stays before this boundary; preserve an existing caller tx.
conn = session.connection()
if not conn.connection.driver_connection.in_transaction:
    conn.exec_driver_sql("BEGIN IMMEDIATE")
# Word rechecks policy with column-level SELECT, then both services cache targets.
# Existing stale read snapshots fail write upgrade; caller owns commit/rollback.

# Wrong for replacement: only advance the counter, or copy online state from history.
# Correct C6 caller (§18 C6 S3b-2b restore apply): exclusive admission, current admin/full reviewed tag,
# protected pre-state + validated graph/proposal/receipt in one IMMEDIATE transaction.
rotate_project_design_identity(session, project_id)
# The caller commits once; this primitive alone is not a review/restore engine.
```

```javascript
// Wrong: latest tag + old editor data silently bypasses conflict review.
await save(oldDraft, (await loadLatest()).revision);
// Correct: ordinary save uses loaded.revision; only explicit reviewed
// confirmation may use reviewed.revision with the frozen original intent.
// Wrong: selectedId + a newly fetched list tag relabels an older management buffer.
// Correct: freeze the actual loaded row(s) at opening/start; no pre-write fetch.
const revision = requireMatchingDesignSeeds(openingVisit, chosenForm);
await api.postWithMetadata(relationUrl, payload, { revision });
// Whole-form copy likewise supplies its displayed source snapshot's full tag.
await api.postWithTransitionMetadata(copyUrl, {}, { revision: sourceRevision });

// Wrong: adopt whatever tag the last response carried (blesses reviewed or
// external state into an older snapshot).
snapshot = { revision: accepted.revision, data: accepted.before };
// Correct: record the own link, advance only an exact-tag snapshot with an
// exactly derivable effect, and upgrade older baselines along the own chain.
chain.record(accepted.baselineRevision, accepted.revision);
snapshot = advanceOwnSnapshot(snapshot, accepted, { method, url, body });
const baseline = upgradeOwnBaseline(frozenBaseline, [snapshot], chain);

// Wrong: a later candidate tag alone proves this old canvas is safe.
// Correct: record valid server evidence, require that exact after-tag,
// and prove reachability from the old host before any assignment.
const canAdopt = isCurrent()
  && recordOwnTransition(chain, projectId, transition)
  && candidate.revision === transition.revision
  && provenOwnCandidate(chain, {
    fromRevision: snapshot.revision,
    candidateRevision: candidate.revision,
  });
// Installation must still preserve dirty buffers and recheck operation lifetime.
// Wrong: fieldProof => advance both forms and fields while forms rows stay old.
// Correct: each retained projection passes its own from-tag gate; a full forms
// refresh replaces forms data+tag together, without relabeling old field/history.
// Wrong: unchanged raw input alone permits an older reload to clear history.
// Correct: check lifetime before warnings, then raw input + both projections +
// own tag/receipt + busy state synchronously before installation/history clear.
// Wrong: list completion requires the original form selection, or its freshness
// basis was captured at POST start before adoption/selection activity finished.
// Correct: keep adoption selection-bound but list feedback project-bound;
// capture the fallback basis at read start and check the actual current copy id.
```

---

### 18. Administrator Formal Archives and Frozen Rendering

#### 1. Scope / Trigger

Any change to persisted-design capture/codec, formal original generation, archive metadata/files, administrator archive UI/API, product exchange or final project purge must keep this boundary synchronized. C2 implements standalone formal pairs and shared pure adapters, not C3 comparison, C6 project restore/quick scheduling, C7 full-system packaging/retention or C8 recovery. Manual history has no automatic eviction. A product `.db` exchange is not a faithful system backup.

#### 2. Signatures

- `design_snapshot_service.py`: `capture_project_design(Session, project_id) -> FrozenProjectDesign(payload_json, content_hash)`, `decode_project_design(payload_json)`, `assert_formal_renderable(snapshot)`, `describe_history(kind, origin, storage_source, artifact_kinds=())`.
- `frozen_render_service.py`: `freeze_render_input(design, column_widths=None, logo=None) -> FrozenRenderInput`; `render_frozen_pair(inputs, output_directory, *, bake_toc=True) -> tuple[OriginalArtifact, OriginalArtifact]`; fixed artifact kinds `ecrf|acrf`, fields `kind/byte_count/sha256`. The in-process engine/materializer is disposable rendering, never a live restore/import entry.
- Internal adapters: `ExportService(session, *, logo_resolver=None, document_saver=None)` keeps ordinary defaults; C2 supplies the bounded saver for both initial and TOC-update saves. `frozen_render_windows.py` owns `worker_standard_streams()` and the lazy `windows_worker_process(command, *, cwd, env)` factory. Its `frozen_render_windows_process.py` context manager owns creation-time JOB_LIST/HANDLE_LIST binding, returned-thread resume, bounded communication and native teardown. The old `windows_worker_job(process)` is isolated post-create prototype code, never a production launch path. These adapters are not public commands, storage/auth schemes or a platform-support declaration.
- Private online tables: `design_baseline` (completed immutable payload/provenance/layout/hashes/storage identity), `design_baseline_artifact` (two fixed-kind deferred-FK indexes), `design_baseline_capture` (unique project/actor/request binding, input digest, pending/failed/completed/deleted state). `init_db()` installs guards via `initialize_design_baselines`; external/import render contexts never do. `HISTORY_PRIVATE_TABLES` belongs to the product-export exclusion registry.
- Browser routes under `/api/admin/projects/{project_id}/design-baselines`: `GET|POST /`; `GET /capture-context`; `GET /requests/{request_id}`; `GET|DELETE /{baseline_id}`; `GET /{baseline_id}/originals/{kind}`. Project selection uses `GET /api/admin/design-baseline-projects`.
- `POST` closed body: `{request_id: lowerHex32, label: string(1..100), remark?: string(0..2000), column_widths?: object, retry?: strictBoolean}` plus exact `If-Match` from capture-context. `DELETE` closed body: `{confirm_pair_loss: true}` with literal boolean validation, not numeric1/string truthiness. Lists use `limit=20` default/max100 and nonnegative offset (project selector explicitly requests100).
- Frontend: lazy `DesignBaselinesView` in App's admin KeepAlive; `useDesignBaselines(active)` owns each host's formal/quick list/detail state and tickets; `DesignBaselinePreview` delegates to the shared Word preview and pure frozen-graph adapters. `api.getOriginal(url)` uses the existing authenticated GET boundary and returns `{blob, sha256}` without cache. `api.del(url, {data, withResponse:true})` is opt-in JSON deletion; legacy deletion return/request semantics stay unchanged.

#### 3. Contracts

**Archive lease admission:** Run browser/admin preflight authentication under a physical read `BEGIN` before any user SELECT, then discard that snapshot with rollback. Only after acquiring project access/removal protection may a fresh `BEGIN`/`BEGIN IMMEDIATE` establish the current authorization, active-project and history snapshot; release its transaction before releasing protection. Preflight preserves401/403 before disclosing busy state. Never carry its snapshot across lease admission: a deletion committed in the gap must be observed as404, not stale metadata followed by missing-file500; role/auth-version/recycle changes in the gap must also be rechecked. This refines the following coherent-snapshot rule without changing ordinary owner or Agent gates.

1. Within one real short SQLite snapshot, establish `BEGIN`/`BEGIN IMMEDIATE` **before** current browser-JWT/admin/project authorization and revision/graph reads. No owner-helper broadening or nineteenth-writer/Agent wire change. Target must be active and each resource must belong to that exact project. Every read, replay, download and delete repeats current authorization.
2. Canonical schema1 includes explicit design columns from project plus all nine dependent tables, including unplaced libraries and registered legacy `field` rows. Preserve source IDs, case, nulls, order and persisted annotations; no authoring validators, autoflush, repair or runtime account/control rows. Model-column classification drift fails visibly. Nonempty legacy `field` is represented but currently refused for formal rendering, never silently dropped.
3. Freeze actual bitmap bytes with bounded reads/link/file-identity checks, plus explicit independently authored layout matching actual table identities/counts. Design/reference, actual asset, layout and original checksums are distinct. Capture-context pairs its snapshot with `source_revision` in body and `X-CRF-Design-Revision`; the host refuses mismatched envelopes. It cannot flush another browser's drafts/annotations or inherit designer localStorage. Browser-only row heights are not Word inputs.
4. Commit pending identity and release the live writer transaction before real sequential eCRF/aCRF rendering from one frozen input in an internal standard-library subprocess. No app/bootstrap/live config swap or durable queue. Reauthorize current token/admin/active project before completed DB publication; project incarnation must match, but ordinary later design writes do not invalidate frozen originals. Both files must validate before a completed immutable row can exist; original index insertion uses deferred FK before the guarded parent insert.
5. Bind request ID to project, current actor and canonical label/remark/layout/source revision. Identical completed replay returns the same record even after design edits; changed input conflicts. Pending/failed work requires explicit retry; active same-request work refuses overlap. Deleted identities remain tombstoned, never recreate. A lost/unknown commit outcome retains possibly committed files and requires status lookup, not automatic retry or guessed cleanup.
6. Downloads use retained bytes with exact indexed size/SHA-256 and safe fixed filenames; missing/corrupt/shared/linked files fail instead of rendering replacements. All dedicated route successes and handled errors are no-store; no raw paths, request values, tokens or private file identity in public DTOs. Immutable creation timestamps use naive UTC persisted values and explicit `Z` response strings, without changing existing recycle timestamp semantics.
7. Optional `CRF_STORAGE_DESIGN_HISTORY_PATH` (or `storage.design_history_path`) defaults to database-parent/design_history. Keep it private and separate from DB, uploads and public/static assets. Implemented overlap checks cover DB ancestry, uploads, repository frontend/assets/backend uploads and `CRF_STATIC_DIR`; links are refused. Operators must keep it outside transient-resource and future package roots. Opaque server keys, private staging and atomic move precede DB completion. Explicit cleanup pins **every ancestor** from root with non-following directory handles before relative unlink; checking lstat then opening a full path is insufficient. Preserve unknown/shared files and observable post-commit orphans; never sweep manual history. Unsupported safe-unlink platforms retain/warn.
8. Product full/user/project exports copy only product objects; no whole-DB backup, and private tables are never created, copied or dropped. A fresh private temp DB attaches the source `mode=ro`, reads `src.sqlite_master` first inside one transaction to pin one snapshot, mirrors page_size/auto_vacuum/user_version/application_id/WAL, then recreates tables → explicit indexes → same-name row copies → `sqlite_sequence` alignment → triggers/views in VACUUM order; user/project then prune and VACUUM that copy. One ASCII-case-folded registry (`AGENT_PRIVATE_TABLES`, `HISTORY_PRIVATE_TABLES`, `project_design_state`, fixed revision trigger names) is skipped by the planner and DENYed by the authorizer. SQLite's whole-table transfer copy can skip the source READ check and authorize only the target INSERT, so every copy statement keeps one name for source and target. The planner statistics tables `sqlite_stat1`, `sqlite_stat3` and `sqlite_stat4` (exact names, ASCII case-folded) are skipped; other unsupported objects (virtual/unknown `sqlite_%` tables, non-DDL rows) fail closed with 400 `EXPORT_SCHEMA_INCOMPATIBLE`; an unattachable source returns a sanitized 500; every failure removes the temp file and journals. The source URI comes from `src.utils.readonly_uri` (a UNC host becomes a four-slash URI; not run on Windows). Known limitation: a generated-column table that needs SQLite's fallback copy returns a generic 500. For supported schemas, output stays logically equal to the former backup→strip→VACUUM result (case-variant private tables are now also excluded); imports/merge/clone never inherit history, source content unchanged. Faithful future C7 DB/files sets use a separate inclusion boundary. Recycle retains local history; both final-purge callers hold `reserve_project_history_purge` across DB delete/commit and explicit local cleanup, and apply the C6 H3 limit below under their write lock. Active history readers/captures or artifact leases block removal. Logo cleanup still uses its existing helper. Package-owned independent copies are not live-history purge targets.
9. Capability `data_only|formal_pair`, origin `manual|scheduled|restore_protection`, and storage source `live_history|full_set` are independent. `describe_history` only reports originals for an actual complete pair. C2 produces manual/live formal pairs; the additive C6 S1b read extension below composes persisted formal/quick records without producing any history. S4a-1 exposes both kinds in the list and read-only quick details; comparison selection stayed formal-only until S4b-2, which admits both kinds (mixed pairs on the composed endpoint, Word report formal-only; host contracts below). Pure full-set readers are a C7 handoff, not a claimed producer.
10. Host callbacks require uninterrupted project/lifetime/auth generation; deactivation/logout/session loss/disposal discards late results and follow-up reads/downloads. Confirmed deletion rechecks the original scope after the dialog resolves. Uncertain creation preserves the original request payload/id for explicit status/retry; no implicit revision refresh/review overwrite. Unrelated theme storage events do not discard creation input. Keep the shared `normalFillChars(index, group, scope)` callback shape and full-size paper inside this host's scroll viewport. Mirror current Word form ordering (`NULL` compares as999999, not0) and option NULL-last ordering without rewriting persisted values. Ordinary editor/export workflows remain unchanged.

**C6 exclusive admission (implemented by "C6 S3b-2b Restore Apply" below):** RWG adds an internal rotate+advance primitive, not a restore producer. A C6 replacement route must choose `project_history_removal` exclusion before its authoritative transaction; shared `archive_scope` access alone is insufficient, and removal must not be nested inside an already-held shared lease. Discard preflight state, reauthorize current admin/active project/full reviewed revision after admission, and hold exclusion through the one graph/protection/proposal/receipt/rotation commit. Do not call purge or cleanup merely to obtain exclusion. Existing C2 publication incarnation checks remain defense in depth: a synthetic bypassed-overlap must fail truthfully with `BASELINE_PROJECT_CHANGED`, without a completed row, leaked lease or staged-file-success claim. Full C6 graph replacement is "C6 S3b-2b Restore Apply"; real recovery acceptance remains separate work (C5).

Approved finite safety budgets, not capacity guarantees: request256KiB;4096 cumulative explicit width entries;50000 cumulative design rows;32MiB canonical UTF8;5MiB Logo;64MiB/DOCX,128MiB pair,256MiB expanded validation/DOCX;300-second pair deadline, one admitted render per application process;1GiB staging-volume free preflight. Exceeding a budget never truncates a supposedly complete pair or evicts history. Deployment remains single process/instance.

**Internal Windows/save boundary:** Each C2 DOCX is exclusively created and held by a seekable sink that rejects write/seek/truncate beyond64MiB before changing its file. Both ExportService save points use this adapter; OPC writer closure must precede the owned file's closure even on failure, with package parts equal to the default serializer. Ordinary exports keep their default saver. Borrow valid Python streams; recover absent streams only from inherited pipe handles through non-inheritable owned duplicates, never global stdio mutation/devnull/ordinary GUI startup. Flush the closed diagnostic protocol and close only owned duplicates. Windows C2 rendering skips external TOC precomputation, preserves nonempty fallback/PAGEREF/updateFields and inserts a visible Word-update notice; that path is enabled only through the creation-time contained worker, and Linux/ordinary export defaults are unchanged.

**Windows creation-time ownership / capability:** The earlier CREATE_SUSPENDED→Job-assignment path was removed after an independent finding and native reproduction of pre-admission parent-loss leakage. `windows_worker_job(process)` is isolated prototype code, never a production primitive. The enabled path uses CreateProcessW/STARTUPINFOEX with a new non-inheritable kill-on-close job in PROC_THREAD_ATTRIBUTE_JOB_LIST and exactly three child stdin/stdout/devnull handles in HANDLE_LIST; it resumes only the returned thread handle, with no post-create admission/PID reopening/fallback. JOB_LIST requires Windows10/Server2016+. `_communicate_worker` validates the bounded common request before routing Windows to `_communicate_windows_worker`; missing required APIs/attributes map to501 `BASELINE_PLATFORM_UNSUPPORTED`, timeout to504. Its native context kills/reaps/joins on every failure, so the parent must not restart communicate after a failed thread start merely to drain. Only successfully started I/O threads enter the join list. At most two threads/4096 diagnostic bytes; normal close must surface late read/close errors. POSIX Popen/session/group cleanup is unchanged.

Main's native synthetic checks cover creation failure, pre-/post-resume parent loss while the outer guard remains open, descendants holding pipes, unread2MiB input/timeout, response bounds, real paired originals,64MiB write/seek/truncate and injected DOCX/second-output failures. The actual unchanged-spec console=False EXE completes the private pair and rejects invalid input; the enabled native source parent also returns verified originals and504 with slot release. These are not fake-kernel, whole desktop GUI, new-authenticated-browser or Word/WPS/macOS proofs. The original UNC import stall was avoided with separately approved Windows-local trusted staging; its ultimate cause is not asserted. Native readiness reuses base packages read-only, including three unchanged pip-check conflicts, not full dependency isolation. Detailed commands/provenance/failures live in C2 verification.md.

#### 4. Validation & Error Matrix

| State/input | Required result |
|---|---|
| Missing/invalid browser JWT or stale auth_version; Agent credential |401; no archive disclosure/completed publication |
| Current non-admin / post-render role loss |403; no completed pair |
| Missing/recycled/wrong-project resource |404, no foreign payload |
| Missing `If-Match` / changed state before capture |428 `PRECONDITION_REQUIRED` /409 `STALE_STATE`; no capture row |
| Changed request input / deleted replay |409 `BASELINE_REQUEST_CONFLICT` /410 `BASELINE_REQUEST_DELETED` |
| Active same request / renderer busy |409 `BASELINE_CAPTURE_PENDING` / `BASELINE_BUSY`; no unbounded queue |
| Deletion commits before read-lease admission |Fresh protected snapshot returns404, never a missing-file500 from stale metadata |
| Valid deletion overlaps an admitted original read |409 `BASELINE_BUSY`; read retains exact original bytes; protection releases on success/error |
| Unknown fields/bad ID/widths/confirmation/unsafe Logo |422 safe bounded validation; no echoed input/path |
| Request/graph/file/expanded budget exceeded / low disk |413 limit failure /507 `BASELINE_STORAGE_FULL`; history retained |
| Pair deadline / unsupported Windows |504 `BASELINE_RENDER_TIMEOUT` /501 platform code |
| Second original/render failure |No completed pair; failed request visible, operation-scoped compensation only |
| Initial/final DB commit fails |No pre-commit unlink; retain uncertain completed state and instruct lookup |
| Saved file missing/hash-size mismatch |500 `BASELINE_INTEGRITY_FAILED`; no regeneration |
| Unlink/unknown/shared file after successful deletion |DB deletion stands, cleanup false/warning, private residual retained |

#### 5. Good / Base / Bad Cases

- Good: admin captures another-owned project's persisted revision, owner edits during rendering, original pair still contains only captured design/layout/Logo; exact saved downloads remain unchanged.
- Base: no overrides/Logo uses server automatic layout; ordinary export creates no history; recycled project keeps originals until final purge.
- Bad: read the live DB/Logo separately for each file; label incomplete staging as complete; replace missing originals by rendering; reuse an old deleted request; apply the product-export exclusion to a faithful C7 backup; unlink through a checked-but-replaced ancestor.

#### 6. Tests Required — Assertion Points

- Backend `test_design_snapshot.py`: closed registry/unplaced/legacy/privacy/hash and real WAL multi-connection coherent race, no autoflush.
- `test_frozen_render.py`: real pair/frozen Logo/actual explicit widths, pre-write/seek/truncate and expanded ZIP limits, both save callbacks, OPC parts/finalizer ownership, Windows-only TOC notice, safe child diagnostics, Windows atomic transport routing/error cleanup for both TOC settings and501 without unsafe fallback when capability is unavailable, recovered protocol streams, private import failure, timeout/busy/partial failure and parent-I/O-error POSIX process-group cleanup (including an already-gone group). Native acceptance additionally covers parent loss immediately after creation/before resume, not only after admission.
- `test_frozen_render_windows.py`: fixed-width Win32 ABI/large handles, job/thread ownership and admission/close failures, borrowed/recovered streams, invalid/nonpipe handle refusal, duplicate/CRT transfer and partial-failure cleanup. Linux fake-kernel tests must not be presented as native missing-stdio/package proofs; actual native pair/byte/deadline and no-console tests remain a separate required gate.
- `test_frozen_render_windows_process.py`: creation-time attributes/fixed-width process ABI, three-handle allowlist/no job inheritance, returned-thread ownership, unsupported/setup failure without fallback, bounded input/output and cleanup, partial/adoption/late pipe errors, first/second Thread.start failure without joining unstarted threads, and exit/wait failures. Actual native pre-resume parent loss and an unchanged console=False package are separate gates with main-owned runtime evidence; statement coverage cannot replace them.
- `test_design_baseline_models.py` / `test_design_baseline_storage.py`: paired deferred parent insert, immutable metadata/index, tombstone binding/no revision change; exact bytes/links/leases, directory **and ancestor** replacement, disk refusal/cleanup failure.
- `test_design_baselines.py`: current admin/Agent/owner/resource checks, physical BEGIN-before-auth, real pair/download, stale/missing revision, replay/conflict/deletion, render-time role/auth/lifecycle changes, commit faults/explicit retry and frozen Logo. Fresh file-backed WAL connections must also cover delete-before-read-admission→404, admission-gap role/auth-version/recycle changes→403/401/404, admitted-read deletion→409 with exact bytes, and unauthorized busy-project requests→401/403 without leaked leases.
- `test_design_baseline_exchange.py` / `test_design_baseline_purge.py`: all product exports exclude history with no residual bytes or source mutation; faithful copy includes; import/merge/clone exclude; recycle retention, both callers commit-before-unlink/rollback/active protection and sealed-copy independence. `test_database_export_product_copy.py`: no whole-DB backup, private operand or DROP; logical equality with a frozen legacy backup→strip→VACUUM oracle (WAL production and rollback legacy shapes × full/user/project); one pinned snapshot with an unblocked concurrent WAL writer; temp/journal cleanup on every failure; sanitized missing source; import parity with fresh online state; registry/plan/DENY units and fail-closed unsupported objects.
- Frontend `designBaselinePreview.test.js` / `useApiOriginals.test.js`, mounted `DesignBaselinesView.spec.js` / `DesignBaselinePreview.spec.js` / `AppDesignBaselines.spec.js`: composed grouping/counts, strict project/kind/quick-detail identity, no quick mutation/original actions, shared-safe readonly rendering, preserved nullable ordering, independent manual widths and callback signatures, narrow-screen paper scrolling, no designer storage, original checksums/download URL cleanup, no automatic retries, uncertain lookup, explicit whole-pair warning/cancel, late project/session/deactivation/disposal responses and admin-only navigation.
- Full same-configuration backend/frontend coverage must remain >=80% and nondecreasing against the recorded raw baseline. Preserve runner/clock/warning gates. Authenticated desktop/narrow/subpath browser, real Word visual and packaged Windows checks are separate evidence, never inferred from source/component/API tests.

#### 7. Wrong vs Correct

```python
# Wrong: live rendering twice and unlink before commit can lose retained history.
render_live(project_id, "ecrf")
render_live(project_id, "acrf")
path.unlink()
session.commit()
# Correct: one frozen input, validated pair, current-admin DB publication;
# deletion reserves readers, commits DB first and performs safe explicit cleanup.
inputs = freeze_render_input(captured_design, explicit_layout, captured_logo)
artifacts = render_frozen_pair(inputs, private_stage)
# publication owns reauthorization + artifact/immutable parent insertion + commit
with reserve_project_history_purge(session, project_id, config) as files:
    logo = purge_project(session, recycled_project)
    session.commit()
    files.cleanup_after_commit()
    if logo:
        delete_file(PROJECT_NAMESPACE, logo)
```

#### C6 H1 Accounting Boundary

H1 adds online-only `design_quick_safety_state` and four usage/count projections on project status, maintained with snapshot mutations and audited at online startup; product exchange excludes this fifth quick-private table and faithful images retain it. The executable schema/migration/guard/error/test contract lives in [backend database guidelines, C6 H1](../backend/database-guidelines.md#scenario-c6-h1-private-usage-accounting). H1 alone adds accounting only. **H2 (implemented, not independently deployable)** publishes strict positive paired budgets through `GET/PUT /api/admin/quick-history/safety` and turns NULL/broken accounting into a pause of new automatic capture, automatic retention and new restores, with exact stored-byte/physical-reserve admission in the final writers, schema-compatible pause reporting, a truthful cleanup preview, replay-first restore admission and the human-approved independent retention pass on a valid configured quota/reserve pause. Public S1b/S2/S3/S4 capture/read/preview signatures stay unchanged; the only new surface is the global safety GET/PUT and its `QuickHistorySafetyView`/`QuickHistorySafetyUpdate` DTOs. Neither H1 nor H2 deploys independently. H3 (purge limit and recycled pre-cleanup) and H4 (restore priority) are implemented; see the next section.

#### C6 H3 Purge Limit, Recycled Pre-Cleanup and H4 Restore Priority

Code: `project_purge_service.py`, `recycle_bin_cleanup_service.py`, `routers/admin.py`, `recycled_quick_history_service.py`, `routers/recycled_quick_history.py`, `schemas/recycled_quick_history.py`, `design_baseline_state_service.py`, `design_quick_round_service.py`, `design_restore_preview_service.py`, `design_restore_apply_service.py` ↔ `AdminView.vue`, `RecycledHistoryCleanupDialog.vue`, `useRecycledHistoryCleanup.js`.

1. **Limit.** `PURGE_MAX_HISTORY_BYTES = 256 MiB` of stored quick payload and `PURGE_MAX_HISTORY_ROWS = 5000` for snapshots + reviews + receipts; equality passes. Metadata only, payloads are never read. Formal archives, agent rows and the design graph are not limited.
2. **Both purge callers** take the exclusive history lease, end the read state, open `BEGIN IMMEDIATE`, reload the project with `populate_existing`, recheck `deleted_at` and the limit, then purge. Every refusal or skip rolls back. SELECT opens no transaction in this app and recycle-bin restore takes no lease, so a check outside the write lock is not enough. `purge_project` loads the design graph in bulk first; one lookup per field would lengthen the lock.
3. **Manual refusal:** 409 `{"detail": {"code": "PURGE_HISTORY_LIMIT", "message": ...}}`, with a separate message when receipts alone exceed the row limit.
4. **Automatic cleanup** selects targets as if nothing were blocked, then moves blocked projects to `blocked_ids`. A blocked project never causes a newer project to be deleted instead. `total_bytes_after` and `would_converge` describe the real result; the run result has `blocked_count`.
5. **Additive fields:** recycle-bin rows `quick_history_bytes`, `quick_history_count` (snapshots + reviews + receipts), `purge_block_reason` (`history_bytes`, `history_rows` or null); cleanup preview items `purge_block_reason`, and blocked rule matches are listed but not deleted.
6. **`GET /api/admin/recycled-projects/{project_id}/quick-history`** (current administrator, shared lease, one read snapshot): counts, limits, reason, `pinned_count`, project totals `scheduled_count`, `protection_count`, `last_capture_seq`, and `batch` = the oldest unpinned snapshots within 500 rows / 64 MiB. An active or missing project is 404.
7. **`POST .../quick-history/cleanup`** takes exactly `{snapshot_ids: 1..500 unique 32-hex, confirm_history_loss: true}`, 64 KiB cap. Exclusive lease → `BEGIN IMMEDIATE` → reauthorize → recycled → all ids present (409 `RECYCLED_HISTORY_CHANGED`) → no active pin (409 `BASELINE_BUSY`) → delete → commit. An uncertain result is 500 `RECYCLED_HISTORY_CLEANUP_FAILED`. Receipts, highwater, files and design rows stay.
8. **UI.** One confirmation is bound to the project totals and `last_capture_seq`; batches then run one after another and end when the reason is null, nothing is deletable, 停止 is pressed, the dialog closes or anything fails. A higher sequence than confirmed asks again. A batch is never resent; an uncertain result offers only a re-read. Closing or switching while a batch is in flight refreshes the recycle bin at once and again when that batch settles. 彻底删除 stays a separate action.
9. **H4 slot.** One condition guards the process heavy slot. Preview and apply wait up to `MANUAL_SLOT_WAIT_SECONDS = 10` before any transaction, at most `MAX_MANUAL_WAITERS = 4`; a nonblocking attempt fails while someone waits. The order is slot → lease everywhere, and the lease is released first. Leases never block, so no cycle exists.
   - **Pending marker.** Waiting holds no lease, so a receipt lookup can run while an apply waits. Apply therefore enters `pending_restore(project_id)` before the slot wait and leaves it after slot and lease are released. The lookup reads the marker before its query: a committed receipt is still 200, otherwise a pending project answers 409 `BASELINE_BUSY` (unconfirmed), never 404. Reading the marker after the query, or omitting it, tells the administrator "not applied" about a restore that then commits.
10. **Round.** Before each unit the round waits up to 30 s, holding nothing and checking `stop` every 0.25 s, while the slot is busy or a restore waits. After that the unit is tried once and may be `skipped_busy`; the round always moves on.
11. **Tests:** `test_project_purge_limit.py`, `test_project_purge_bulk_load.py`, `test_recycled_quick_history_api.py`, `test_design_restore_priority.py`, `RecycledHistoryCleanup.spec.js`; opt-in `CRF_C6_H3_MEASURE=1` `test_project_purge_measurement.py` fails above 1.0 s lock hold or competing wait.

#### C6 S1b Read Extension

##### 1. Scope / Trigger

S1b-1 adds current-admin reads over existing formal/quick history, metadata status and file-only policy defaults; S1b-2 adds a project cleanup-preview GET and pure retention projection; S1b-3 adds file-policy publication; S1b-4 adds explicit single quick-history deletion. None creates snapshots/review pins, executes automatic cleanup, schedules, restores or reports. The separate S4a-1 host below consumes accepted reads without enabling the remaining APIs. Preserve S1a schema/codec/guards, ordinary owner/Agent realm, original C2/C3 endpoints and unsatisfied pre-S2 F2 gate. Synchronize this subsection, config/reader/retention/deletion/DTO/router, tests and docs. The historical Read Extension heading remains stable for links; it no longer means all S1b endpoints are GETs.

##### 2. Signatures

- Existing `routers/design_baselines.py`: GET `/api/admin/projects/{project_id}/design-history`, `/{record_id}` and `/comparison`; global GET `/api/admin/quick-history/status` and `/policy`. No new router module or writer classification. S1b-2 GET `/api/admin/projects/{project_id}/quick-history/cleanup-preview` uses the same project scope and accepts no query/policy override; `QuickCleanupPreview` is its closed response.
- `design_quick_reader.py`: `ComposedHistoryReader(scope).list(limit,offset)`, `.detail(record_id)`, `.read(record_id)->CapturedDesignRecord`; `compare_history(scope,query)`, `history_status(scope,limit,offset,*,automatic)`, `policy_view(scope)`, `age_cutoff(policy,naive_utc_now)`, `cleanup_preview(scope,*,automatic)` (S2b added the required keyword-only live-loop flag). Pure `design_quick_retention.py`: frozen `RetentionRow(id,capture_seq,origin,stored_bytes,expanded_bytes,past_age)` and `RetentionPlan`; `plan_quick_retention(rows,policy,*,pinned_ids,lifecycle,latest_valid)` has no IO/mutation/clock reads and reuses the existing `take_deletion_batch`.
- S1b-3 PUT `/api/admin/quick-history/policy`: synchronous global current-admin save, `QuickHistoryPolicyUpdate -> QuickHistoryPolicyResponse`; complete body `{age:{enabled,days},size:{enabled,bytes}}`,64KiB cap and no query/interval/path/retry/force/config-map keys. `config.update_config(updates,path=None,*,validate_before_publish=False)->AppConfig` defaults unchanged for C11/template; only this route opts in. `ConfigUpdateError.kind=config_invalid|write_failed` exposes fixed text, never raw exceptions. No new router/writer inventory classification, env key, revision/ETag or worker flag.
- S1b-4 DELETE `/api/admin/projects/{project_id}/quick-history/{snapshot_id}`: synchronous `QuickHistoryDelete -> QuickHistoryDeleteResponse`, required closed `{confirm_history_loss:true}` with before-validator `is True`, not numeric1/coerced strings. Existing OpaqueId, no query keys,4096-byte query cap and unchanged guarded DELETE256KiB body cap. Exact200 `{deleted:true,id,capture_seq,origin,stored_bytes}`. `design_quick_deletion_service.delete_snapshot(scope,snapshot_id)->dict` uses caller admission/Session and owns one commit; no new public helper/config/env/Agent/RWG inventory.
- `schemas/design_quick_history.py`: discriminated `HistoryItem`/`HistoryDetail`, `DesignHistoryList`, `QuickHistoryPolicyUpdate`, `QuickHistoryPolicyResponse`, `QuickHistoryStatus`, `QuickCleanupPreview`, `QuickHistoryDelete`, `QuickHistoryDeleteResponse`. `config.DesignHistoryConfig.quick` is file-only, not an environment override or worker flag.

##### 3. Contracts

- Reuse §18 preflight rollback→shared lease→fresh physical read BEGIN/current-admin/project checks before disclosure. Global metadata/policy use the same fresh admin reads without project leases. Ordinary owners/Agents remain denied. No read DML/commit/pin/file creation or background work; handled responses are no-store.
- One composed list groups formal rows first in existing C2 created_at DESC/id DESC order, then quick rows by capture_seq DESC regardless of equal/backward clocks or protection origin. It is not an interleaved timeline, newest-usable proof or cursor. Default20/max100; offset0..2**63-1. Return items,total,formal_total,quick_total,limit,offset from one snapshot; offset may drift between requests. Metadata SQL defers formal snapshot_json/layout_json with raiseload and never selects quick payload, including count subqueries.
- Formal item/detail shape remains C2's; quick item exposes id/project_id/capture_seq/created_at/source_revision/creator_user_id(nullable)/creator_name/label/remark/kind/origin/storage_source/codec/snapshot_schema/restorable_version/stored_bytes/expanded_bytes/content_hash/restorable_hash/capabilities. Quick kind=data_only, origin=scheduled|restore_protection, no artifacts/snapshot/payload/column_widths in list. Detail adds validated snapshot only. UTC instants use microseconds plus Z. Metadata does not claim payload integrity.
- Resolve IDs project-scoped in both tables under the read snapshot; same-project cross-table collision is a stored-integrity failure. Different-project matching IDs are not collisions. Quick detail/comparison verify codec plus payload/row/request project agreement without original/Logo/file calls. Formal detail delegates unchanged C2 detail checks; formal comparison delegates `LiveBaselineReader` including exact retained-original verification. New comparison reuses C3 closed query/result/hash/limits with either direction; no new report. Original formal comparison/report endpoints stay formal-only.
- Close duplicate/unknown query keys. List/status accept limit/offset only, detail/policy/cleanup-preview accept no query, comparison retains §19 query. Query cap4096 bytes; never echo request values. Opaque IDs retain lower-hex32 validation.
- Policy view: age={enabled:true,days:7}, size={enabled:false,bytes:null}, interval_seconds=300. Strict booleans/integers; days and nonnull bytes1..2**53-1 for exact browser representation, not a capacity/retention guarantee. Enabled size requires bytes; disabled size may retain a valid inactive value. Closed nested file config rejects unknown keys/interval, including a preexisting unrelated or misspelled design_history section previously ignored by AppConfig; invalid configuration fails startup rather than falling back to defaults. No `CRF_*` override. Read never writes config. Strict UTC created_at<cutoff; underflow means no possible expired row (enabled count0), disabled age countnull. Keep C11 naive-local semantics unchanged.
- Policy publication requires both top-level rules and every nested field explicitly (`model_fields_set`, not default-filled `{}`). Reuse strict file rule types/closed keys and enabled-size validation; disabling size may retain legal bytes or explicitly null it. `BaselineRoute` buffers PUT at64KiB before JSON/auth, preserving POST/DELETE256KiB; malformed/negative Content-Length400, declared/streamed over-limit413 BASELINE_LIMIT_EXCEEDED, exactly65536 bytes allowed. Invalid JSON syntax may precede dependencies and remains a fixed422; DTO errors follow auth. Non-UTF8 or an integer literal beyond the runtime parser limit yields framework400 with fixed detail `There was an error parsing the body` before auth. BaselineRoute catches StarletteHTTPException (including the FastAPI subclass), preserving status/detail/headers and adding no-store; the same shared-guard correction covers existing formal POST body errors. Do not hardcode the runtime digit limit, localize framework text or promise headers for router-level404/405, unhandled500/response validation or client disconnects. Existing global archive_scope discards preflight then fresh read BEGIN/current-admin before the leaf config mutex. No project lease/heavy slot/IMMEDIATE/DB call inside that mutex; DB authorization and file publication are not atomic and subsequent revocation does not cancel admission. POST/PATCH/DELETE remain405; method mismatch bypasses guarded handling and has no new no-store promise.
- Opt-in publication under `_config_lock`: read raw YAML mapping (null/empty means {}, nonmapping including false/0/[] rejected), preserve unrelated/legacy keys, deep-merge only policy, serialize raw YAML, then validate that serialized candidate plus current env overlays as complete AppConfig **before mkstemp**. Never dump effective runtime AppConfig. Create same-directory private temp, write/flush/file-fsync/close then os.replace, cache_clear and return that validated candidate while still locked; no postpublication reload/get_config projection. Route returns only candidate.quick+300. Pre-replace parse/validation/IO failure preserves original bytes/inode/cache, closes owned descriptors and attempts cleanup of only its new temp; cleanup failure logs safely and retains the residual, never sweeps. All admitted helper failures use sanitized errors; logs allow fixed stage/class/errno/numeric YAML position/validation-type codes, never loc (unknown keys can contain secrets), input/ctx/raw values/path/exception string/traceback.
- Same-process saves serialize with last writer winning, preserving disjoint C11/template raw fields; no cross-process/external-editor lock or atomic DB+file guarantee. Synthetic POSIX tests verify symlink-entry replacement without target writes, hard-link separation and a new service-owned0600 file replacing prior metadata; YAML comments/format change. Native Windows permissions/link/open-handle semantics remain unverified and may fail safely. Crash may retain a private temp; file fsync is not directory/power-loss/network-filesystem durability. P1 default helper validation-after-write and P2 lru_cache miss/read versus replace+clear stale insertion are pre-existing shared limitations, not fixed here; admin policy reads keep P2, while the S2 producer avoids it by reading the saved file uncached once per round (C6 S2 below). Every5xx/transport uncertainty requires explicit fresh GET/verification, never automatic save retry or guessed rollback. A policy save starts no job (a running S2 loop applies it from its next round), changes no design/history/status/revision/fingerprint and proves no F2 gate.
- Global status pages project IDs with quick/status rows, including recycled/unowned metadata. Return automatic_capture_available (this process's live S2 loop state, not proof of a run; C6 S2 below), independent nullable capture/cleanup/round codes/timestamps, highwater, per-origin count/stored/expanded/past-age totals and active pins using `consumed_at IS NULL AND expires_at>CURRENT_TIMESTAMP`. Project/round recorded means only that its persisted bookkeeping row exists; a project row may contain sequence highwater alone. It is not proof of a check/capture/cleanup/round run or success: clients inspect each separate nullable outcome code. Missing outcome fields stay null even when recorded=true; absent round is {recorded:false,status:null,checked_at:null}, not fabricated disabled/success. No payload decoding or cleanup capability is implied by status. C11 size estimates remain unchanged.
- Cleanup-preview returns project_id/evaluated_at(Z)/lifecycle(active|unowned)/policy, automatic_cleanup_available (same live loop state; the preview executes nothing), origins, latest_scheduled(null or id/capture_seq/verification=not_checked|valid|unusable), exclusion_reason(null|disabled|unowned), projected_cleanup_status(null|cleanup_complete|cleanup_partial|cleanup_suspended|limits_unmet), projected_cleanup_reason(null|latest_unusable), limits_unmet={age,size}, scheduled_bytes_after_plan/after_batch, full_plan={count,stored_bytes}, next_batch={count,stored_bytes,first_capture_seq,last_capture_seq,partial}. It returns no batch IDs/execution token. Projected status is hypothetical after successful next-batch execution without intervening changes, never a persisted/current N2 result. Disabled rule unmet=null. Disabled takes precedence over unowned; either excludes all candidates, skips payload verification and projects null status. Missing/recycled project stays404 under existing admission; global status owns recycled retained/exclusion metadata. No heavy slot is added to this single-payload detail-like read; job/restore-preview/apply slot rules stay unchanged.
- Four separate retention pools: all quick by origin for statistics; all scheduled stored bytes (including newest/pins) for quota; scheduled past-age for age; eligible scheduled minus verified max-seq scheduled/pins for candidates. One typed UTC cutoff/SQL created_at<cutoff boolean supplies both preview statistics and planner age truth. Underflow has no expired rows. An active project with any rule enabled and scheduled history decodes exactly its maximum-sequence scheduled payload once, even with no candidates; other cases decode zero. Load that row outside a narrowly scoped `_decode` SnapshotError catch: invalid/schema/limit decode failures project suspended/latest_unusable with empty plan and no walkback; unexpected IO/DB/memory faults remain errors. Protection rows never become anchors/candidates/quota. Choose eligible aged rows first, subtract their bytes from quota, then add other candidates in seq ASC until quota met/exhausted; sort the union by seq. Age-unmet concerns retained expired scheduled exclusions except the verified max-seq anchor (always age-exempt); size includes that anchor and pins. Full-plan unmet is independent of batch truncation. Reuse the500-row/64MiB oldest-prefix stored-byte selector with equality allowed/no skipping. Projected priority: suspended > partial > limits_unmet > complete; enabled/no scheduled rows is complete. Pin targets use exactly consumed_at IS NULL AND expires_at>CURRENT_TIMESTAMP, matching the frozen S1a guard;26-character typed microsecond expiry versus19-character CURRENT_TIMESTAMP conservatively retains through the expiry second (under one extra second), never early. No exact-subsecond expiry promise or S1a guard change.

- S1b-4 reuses DELETE archive_scope unchanged: physical admin/browser preflight read→rollback→exclusive project_history_removal→fresh physical BEGIN IMMEDIATE→current admin/active project reauthorization. Manual scope does not require ownership: other-owned/NULL-owner active projects are allowed, recycled/missing404 and ordinary owner403/Agent401. Closed DTO validation follows auth; syntax/body budgets may precede it. Removal/shared lease conflict409 BASELINE_BUSY before DML. No heavy slot, new-payload disk preflight, decode, file/original/Logo call, VACUUM or automatic cleanup. SQLite busy while shared archive_scope begins IMMEDIATE still follows the preexisting generic500 path after unchanged busy_timeout, not a falsely promised coded409; S2a and S3a convert busy only at their own writers (C6 S2; C6 S3a contract 12), so converting it inside the shared archive_scope remains a separate C2 scope decision.
- Deletion resolves project-scoped quick metadata plus formal ID using Core projections only, never payload/snapshot/layout JSON. Same-project cross-table collision refuses500 BASELINE_INTEGRITY_FAILED before DML; absent/foreign/formal-only IDs share404 QUICK_SNAPSHOT_NOT_FOUND. A formal ID in another project is not a collision. Valid/corrupt/latest/protection payloads are all explicitly deletable except active pins. Match the unchanged guard exactly (`consumed_at IS NULL AND expires_at>CURRENT_TIMESTAMP`); active pin409 BASELINE_BUSY with no review identity. Call unchanged `delete_quick_snapshots(session,pid,[id])` then one commit. Trigger IntegrityError containing `pinned quick snapshot` rolls back and maps409, not generic duplicate-data handling. Other service/precommit/commit exceptions roll back and return500 QUICK_SNAPSHOT_DELETE_FAILED with unknown-result/list-verification/no-auto-retry wording. A commit may already have succeeded before an exception: every5xx/transport loss requires explicit list/detail refresh, never inferring retention from rollback or automatically repeating DELETE. Handled success/error no-store; inherited anonymous401 WWW-Authenticate survives (no new challenge-header promise for malformed browser/Agent credentials).
- Explicit payload deletion leaves capture/cleanup progress, sequence highwater, design revision, Agent fingerprint, formal rows/files and immutable receipts unchanged; H1's global/project usage counters receive only the exact payload-byte/count deletion delta (database guidelines, C6 H1). target/protection references on receipts remain scalar. Expired/consumed reviews may CASCADE with their payload, while unexpired/unconsumed ones block deletion. Success INFO logs only project ID/capture_seq/origin/actor ID; error logs only fixed operation/project/class, never raw SQL/binds/error text/payload/label/remark. No immediate physical-file-shrink guarantee. C11 estimate/API stays unchanged and excludes all C6 private rows; quick stored/expanded accounting remains separate.

##### 4. Validation & Error Matrix

| Input/state | Result |
|---|---|
| DELETE missing/false/coerced/unknown confirmation or invalid OpaqueId |422 existing fixed archive validation text, no echoed input; auth precedes DTO validation |
| DELETE missing/foreign/formal-only source; same-project formal+quick collision |404 QUICK_SNAPSHOT_NOT_FOUND /500 BASELINE_INTEGRITY_FAILED; no DML |
| DELETE active review pin / real pin trigger; other service DB/commit failure |409 BASELINE_BUSY after rollback /500 QUICK_SNAPSHOT_DELETE_FAILED and explicit list verification; no auto-retry |
| DELETE expired/consumed review; protection payload with receipt |200; nonactive review may cascade, immutable receipt/highwater/status retained |
| Anonymous/Agent/stale auth_version; current ordinary user |401/403 before busy/project/history disclosure |
| Missing/recycled project or foreign/missing detail |404, indistinguishable missing/foreign detail |
| Missing/foreign comparison record |404 COMPARISON_RECORD_NOT_FOUND; indistinguishable safe response |
| Same-project ID in both tables (list/detail/compare) |500 BASELINE_INTEGRITY_FAILED; no ambiguous result |
| Quick corrupt/mismatched project; codec schema/resource violation |422 SNAPSHOT_INVALID; existing409/413 codec errors |
| Corrupt formal retained original during comparison |500 BASELINE_INTEGRITY_FAILED; no replacement |
| Lease conflict; changed displayed result hash |409 BASELINE_BUSY / COMPARISON_RESULT_CHANGED |
| Duplicate/unknown/bad query or offset outside SQLite integer domain |422 safe response; query budget413 (comparison keeps its own code) |
| Preview max scheduled decode invalid/schema/limit; other read/DB/memory fault |200 hypothetical cleanup_suspended/latest_unusable with retained history; other faults propagate as errors, never cleanup success |
| Preview policy disabled or lifecycle unowned; no scheduled with enabled rules |null projected status/no payload; enabled-empty cleanup_complete projection, no mutation |
| PUT incomplete/unknown/coerced/out-of-range body or malformed JSON syntax |422 fixed policy wording, no echoed input/path; auth precedes DTO validation, not syntax parsing |
| PUT/formal-POST non-UTF8 or integer-literal decoder failure within body cap |400 fixed framework detail before auth, no-store via Starlette base catch; original status/detail/headers unchanged |
| PUT invalid/negative Content-Length; declared/streamed body above64KiB |400 /413 BASELINE_LIMIT_EXCEEDED before auth; handled response no-store |
| Admitted opt-in raw/effective-config invalid; serialization/temp/write/fsync/replace failure |500 QUICK_POLICY_CONFIG_INVALID / QUICK_POLICY_SAVE_FAILED, safe no-store; prior file/cache preserved before replace, explicit GET after uncertainty |

##### 5. Good / Base / Bad Cases

Good: admin reads another owner's/unowned active project, grouped pages cross the formal/quick boundary without loading payload, mixed comparison discloses uncaptured layout/files. Base: before any producer round (jobs disabled or none run yet) quick lists are empty and the round unrecorded; persisted historical outcomes remain truthful. Preview a single old verified anchor as age-met, empty scheduled history as complete, or disabled/unowned history as excluded without payload reads; a corrupt max scheduled row suspends even with no other candidates. Bad: sort quick latest by wall time, invent disabled/success, let a data-only row claim originals, expose private config, accept colliding IDs, use preview batch IDs for execution or create/delete history from GET.

##### 6. Tests Required

`test_design_quick_reader.py` covers strict/default/file-only/JSON-integer/UTC-underflow boundaries. `test_design_quick_history_api.py` covers each route's negative auth, other-owner/NULL-owner access, real WAL admission role/auth-version/recycle changes, zero-DML/no-store, SQL-level metadata-only paging, missing/foreign/colliding IDs, payload-project integrity, exact formal detail/comparison compatibility, mixed directions/original failure, closed/bounded query, maximum valid offset, global fresh-WAL role/auth-version reauthorization, strict cutoff equality, status metadata-only SQL and independent retained lifecycle status. Assert that highwater-only project/empty round rows can be recorded=true while all outcome fields remain null; row presence is not a job result. `test_design_quick_retention.py` covers immutable inputs, age-before-quota unions, sequence/exclusions/age-exempt anchor, rule-null/disabled precedence, corrupt latest, protection-only, unmet versus partial and exact500-row/64MiB no-skip budgets using small metadata. `test_design_quick_cleanup_preview_api.py` covers admin/foreign/lifecycle/fresh-WAL checks, one/zero payload queries, zero DML/files/revision/fingerprint/status changes, scoped latest decode versus read failures, closed query and typed±1day/consumed pins/26-character expiry plus deterministic same-statement strftime/current_timestamp boundary and guard-matching SQL. `test_design_quick_policy_config.py` covers exact serialized candidate validation before temp, invalid YAML/UTF8/nonmapping/nonstring key/unrelated config/env, safe unknown-key/value diagnostics, injected read/dump/mkstemp/fdopen/write/flush/fsync/replace failure with original inode/bytes/cache preservation, missing/null file, raw unknown/legacy preservation without env secrets, synthetic POSIX link/hardlink/0600 ownership, unchanged default caller, event-driven mutex contention with disjoint C11/template-shaped saves, own locked candidate and post-failure lock release, and replace+unlink double failure with exactly safe temp_cleanup/publish logs, unchanged bytes/inode/cache and one operation-owned residual (0600 assertion POSIX-only; restore fault patches before cleanup). `test_design_quick_policy_api.py` covers actual file-backed GET roundtrip (no fixed config lambda), complete/strict/closed request matrix, unknown query, real streamed65536/65537 bytes and declared-length refusal, current-admin negatives (anonymous WWW-Authenticate preserved) and real WAL reauthorization gap, four anonymous PUT/formal-POST non-UTF8/runtime-integer-limit cases with exact fixed400/no-store and unchanged config/cache, JSON syntax422 compatibility, exact safe error codes/no-store and zero DB/history/job/revision/fingerprint effects. `test_design_quick_delete_api.py` covers exact scheduled/protection deletion, other/NULL-owner admission, corrupt latest without decode/file access, SQL metadata-only resolution and one DELETE, unchanged capture/cleanup progress/highwater/revision/fingerprint/formal records and next-sequence nonreuse, exact H1 global/project byte/count deletion deltas, receipt survival, active-pin refusal and real trigger fallback after bypassing the service precheck, expired/consumed review cascade, uniform missing/foreign/formal404, same-project collision500/no DML and cross-project noncollision. Also require closed strict confirmation/ID/query budgets, inherited streamed256KiB equality/overflow, anonymous WWW-Authenticate and Agent/owner refusals before DTO validation, actual separate-WAL role/auth-version/recycle admission-gap changes, shared/removal lease conflict with unauthorized precedence, and underlying delete/IntegrityError/commit faults with safe diagnostics/no-store/released leases. An injected post-successful-commit exception must return unknown-result500 even though the row is gone, proving rollback is not a retention guarantee. Keep original C2/C3, RWG, config/permissions and isolation tests unchanged except the required prior PUT{}405→422 and POST405 control in the history-read suite. Full comparable coverage must not decrease; static/API checks do not establish browser/producer/F2 acceptance.

##### 7. Wrong vs Correct

Wrong: use whole-row count subqueries that select BLOB/JSON; read or save policy then start a worker; publish config before validation, persist env-derived secrets or return another writer's reload; log raw validation loc/input; mark absent round disabled; broaden formal reports. Correct: explicit metadata/count projections under protected reads, nullable recorded status, and separate file-policy PUT using opt-in raw prevalidated publication with safe diagnostics and exact locked result. Wrong: treat policy save/preview as permission to prune, decode a corrupt payload before explicit removal, drop its receipt/highwater, or infer a500 rollback proves retention. Correct: the separate strictly confirmed quick-only DELETE uses exclusive fresh-admin admission, metadata/pin/trigger checks and one commit; refresh list/detail after uncertainty without automatic repeat. This extension supplies no automatic cleanup/producer/restore.

#### C6 S2 Automatic Quick History

##### 1. Scope / Trigger

S2a adds the automatic per-project quick capture/retention unit; S2b adds the round, the 300 s lifespan loop, live availability flags and opt-in synthetic measurements. Trigger: a new background producer and cleanup executor writing private history, plus a cross-layer status/preview DTO change. No restore, UI, Agent, file, rendering, revision or fingerprint effect. The loop is on unless `CRF_DISABLE_BACKGROUND_JOBS` disables all jobs; deploying it outside tests remains a separate human decision recorded with the task, not granted by this contract.

##### 2. Signatures

- `design_quick_capture_service.run_quick_project_unit(project_id,*,policy,session_factory=_app_session,now=datetime.utcnow,clock=time.monotonic,stop=None,free_bytes=database_free_bytes,deadline_seconds=30.0)->QuickUnitResult(project_id,capture_status,cleanup_status,cleanup_reason,captured_seq,deleted_rows,deleted_bytes,persisted,absent,stopped)`; `design_baseline_state_service.c6_heavy_slot()` is one nonblocking process lock (busy `SnapshotError(BASELINE_BUSY,409)`).
- `design_quick_round_service.run_quick_round(*,policy_loader=configured_quick_policy,stop=None,session_factory=_app_session,now=datetime.utcnow,unit=run_quick_project_unit,page_size=100,**unit_options)->QuickRoundResult(status,units,captured,busy,failed,deleted_rows,deleted_bytes,persisted)`; `configured_quick_policy()` is the uncached `load_config().design_history.quick`.
- `background_jobs`: `QUICK_HISTORY_INTERVAL_SECONDS=300`, `_quick_history_loop(stop,run_round,*,monotonic,sleep,interval)`, `quick_history_available(app)->bool`; start creates `app.state.quick_history_stop`/`quick_history_task`; stop sets the event first and awaits the quick task last.
- Reader `history_status(scope,limit,offset,*,automatic)` / `cleanup_preview(scope,*,automatic)`; DTO `automatic_capture_available: bool`, `automatic_cleanup_available: bool`; the router passes `quick_history_available(request.app)`.

##### 3. Contracts

- Unit admission: the heavy slot, then the shared project lease (released in reverse order); either conflict is `skipped_busy` without DB access. Read phase (deferred BEGIN): absent writes nothing; recycled or unowned (NULL/missing owner) persists only `skipped_recycled|skipped_unowned`; active reads full tag R, status and the verified max-seq scheduled row. `unchanged` iff that row verifies and (`source_revision==R` or `last_checked_revision==R` with `capture_seq==last_capture_seq`); cached `failed_limit|failed_invalid` at `failed_revision==R` is not retried; otherwise capture inside the read snapshot, encode outside transactions and round-trip decode; an equal restorable hash is `checked`.
- Publish needs free space ≥1 GiB + 2×stored bytes (else `failed_storage`, nothing deleted), then one BEGIN IMMEDIATE (5 s busy → `skipped_busy`, never persisted) rechecking lifecycle, owner, R and latest identity (mismatch → `skipped_changed`, cleanup reason `changed`). It inserts the scheduled row (`label='自动快照'`, system creator), deletes only the retention `next_batch` (≤500 rows/64 MiB; never the verified anchor, pins or protection rows) and writes status in the same COMMIT. Unchanged/checked/cached units clean in a standalone writer with the same rechecks; a failed capture attempt deletes nothing; an unusable latest is `cleanup_suspended/latest_unusable`.
- Status is UPDATE-then-INSERT and never changes an existing `last_capture_seq` (a new row starts at 0; sequence allocation owns the highwater); every persisted unit writes `checked_at`. `cleanup_reason` is the closed set NULL|`changed`|`cleanup_failed`|`deadline_exceeded`|`latest_unusable`. Follow-up/failure writes are one best-effort attempt, skipped once stop is set and skipped when the latest scheduled identity moved, so a committed capture is never labeled failed. Failures are reduced to codes; logs carry IDs, codes, counts and exception types only.
- Stop is checked before admission; stop and the 30 s cooperative deadline are then checked after latest verification and after encoding; a running statement or codec call is never interrupted. Deadline is `deadline_exceeded` without publish; stop writes nothing.
- Round: the policy is loaded once, uncached (the job never consumes the `get_config` cache, so the S1b P2 stale insertion cannot steer deletion); any load error ends the round `failed_internal` before any unit, while a missing or empty file means the defaults, as at startup. The per-round read briefly opens the file; on native Windows a concurrent save may then fail safely (the S1b open-handle disclosure). Projects are enumerated in keyset pages (`id>after ORDER BY id LIMIT 100`), each in its own short session; stop is checked before every page and unit, and a round is `completed` only if no stop arrived before it finished (a stop during the last unit records `stopped` whatever that unit's outcome); each unit receives `now` itself. `failed` counts units with a failure capture code or a cleanup fault (`cleanup_reason=cleanup_failed`). A unit exception is logged (project ID, type, snapshot code), counted failed and the round continues; an enumeration failure is `failed_internal`. One best-effort `key='round'` row (UPDATE-then-INSERT under BEGIN IMMEDIATE) records `completed|stopped|failed_internal` with `checked_at` at round end; `disabled` is never written; a failed write is logged, not retried. One summary log per round: INFO when anything was captured, busy, failed or deleted, or the round did not complete/persist; DEBUG otherwise.
- Loop: a startup round at once, then rounds due at start + k·300 s; an overrun skips missed slots (no catch-up, one task, no overlap); no round starts once stop is set. Each round runs in one default-executor thread held as a plain Future, not a Task, because `asyncio.run` teardown cancels Tasks only. The loop's first cancellation sets stop and then drains the in-flight phase; a worker error during that drain is logged and the cancellation stays the outcome. `stop_background_jobs` sets stop before cancelling any task. On a forced exit (serve returns without lifespan shutdown), teardown cancels the lifespan and loop tasks together; the lifespan `finally` still runs `stop_background_jobs` and the drain holds, so later lifespan cleanup starts only after the in-flight phase. Drain bound = in-flight phase (including a writer past its last checkpoint and its ≤500-row/64 MiB batch hold, not measured during a drain) + at most one 5 s unit-writer busy wait + the best-effort `stopped` write (≤5 s); measured, not promised. The desktop tray quit (`os._exit`) has no lifespan or drain; only SQLite atomicity protects it.
- Flags: both mean "this process's quick task exists and is not done" (disabled env or a dead task → false; between rounds → true). Freshness comes only from `round.checked_at`, which may predate this process. `automatic_cleanup_available=true` with `exclusion_reason=disabled` means the policy is off. Browser sign-in/out never controls the job, which consumes no browser credential. Leases and the slot are process-local; multiple instances repeat work, kept safe by writer rechecks (single-node limitation).

##### 4. Validation & Error Matrix

| Situation | Result |
|---|---|
| Lease/slot conflict; SQLite writer busy | `skipped_busy`, not persisted |
| Recycled / unowned at read | `skipped_recycled` / `skipped_unowned`; cleanup not evaluated |
| Capture/encode/round-trip `SNAPSHOT_LIMIT_EXCEEDED` / `SNAPSHOT_INVALID` | `failed_limit` / `failed_invalid`, `failed_revision=R`, cached until R changes |
| Low space, disk-full, I/O | `failed_storage`; nothing deleted |
| Writer recheck mismatch | `skipped_changed` with reason `changed` (a cached unit at unchanged R keeps its code) |
| Deadline before the writer; stop between phases | `deadline_exceeded` (a cached unit keeps its code) with reason `deadline_exceeded`; stop writes nothing and the round records `stopped` |
| Stop arrives during the final unit (interrupted, record suppressed or finished) | round `stopped` |
| Policy file unreadable/invalid; enumeration failure | round `failed_internal` (policy failure runs no unit) |
| Policy file missing or empty | defaults (age 7 days on), as at startup |
| Unit raises | WARNING, counted failed, round continues |
| Cleanup fault (status keeps the capture decision) | counted failed; the round summary logs at INFO |
| Round-row write failure | logged, `persisted=false`, summary at INFO, no retry |
| Forced exit (serve returns without lifespan shutdown) | teardown cancels every task; stop is set, the executor-Future drain holds and later lifespan cleanup runs after the current phase |

##### 5. Good / Base / Bad Cases

Good: an unchanged project costs one latest verification and one status write per round; a saved policy applies from the next round; a stopped shutdown leaves history intact. Base: with jobs disabled both flags are false while persisted rows still show historical outcomes. Bad: read the policy through the shared cache, persist busy, label a committed capture failed, start a round after stop, record `completed` after a stop arrived, let later lifespan cleanup overlap an in-flight unit, burst-catch-up after an overrun, or let browser sessions control the job.

##### 6. Tests Required

`test_design_quick_capture.py` / `test_design_quick_capture_cleanup.py` cover the unit matrix on real file-backed WAL: admission, rechecks, cached failures, deadline/stop phases, follow-up guards, memory release and lease interactions. `test_design_quick_round.py` covers keyset paging and ID order, no page read after stop, projects deleted before their page, stop before/between projects and during the last unit (interrupted, record suppressed or finished → `stopped`), isolation with codes-only logs (no exception message or traceback), policy loaded once, fresh `now` per unit, totals and the exact failure classification (five failure codes plus cleanup faults; success/skip codes are not failures), `failed_internal` for policy/enumeration, stale cache versus saved file, fail-closed invalid file, single updated round row, a failed round-row write logged at INFO, and log levels. `test_quick_history_loop.py` covers the 300 s grid, overrun skip, a raising round, stop before start, drain on cancel, stop raised by a bare cancel, a failure during drain keeping the cancellation, teardown cancelling every task (the round finishes before later lifespan cleanup), stop set before any task is cancelled, graceful stop, restart (fresh stop/task/startup round/flag), disabled env, real-round handoff, advertised interval, live flags (none/done/running), rounds continuing after browser sessions end and real rounds through admin status. `test_background_jobs_flag.py` and the docx enabled-start test patch every runner; `test_test_environment_isolation.py` guards the forced disable. `test_design_quick_round_measurement.py` is opt-in (`CRF_C6_S2B_MEASURE=1`, `-s`) synthetic timing evidence only.

##### 7. Wrong vs Correct

Wrong: `policy = get_config().design_history.quick` inside the job — a stale cache insertion keeps deleting under an old rule. Correct: `load_config()` once per round, failing closed. Wrong: `worker = asyncio.ensure_future(asyncio.to_thread(run_round, stop))` — `asyncio.run` teardown cancels that Task with all the others, so the drain returns at once and later lifespan cleanup overlaps the in-flight unit; and draining without `stop.set()` waits for the whole round when only the loop task is cancelled. Correct: `loop.run_in_executor(None, contextvars.copy_context().run, run_round, stop)` (a Future), shield it, call `stop.set()` on the first cancellation, then drain.

#### C6 S3a Restore Plan and Preview

##### 1. Scope / Trigger

S3a-1 adds the pure restore planner (`design_restore_plan.py`). S3a-2 adds one current-admin POST that previews restoring a quick snapshot and pins a 10-minute review. Trigger: a new control API that returns a one-time review credential, a private review writer, and the C3 adapter boundary (§19 contract 2). The preview restores nothing: no design, snapshot, status, revision, fingerprint, file or Agent change; its only write is one review row plus bounded review bookkeeping. Apply and durable outcomes (S3b) and the administrator UI (S4) remain separate work; README/operator text waits for S4.

##### 2. Signatures

- `POST /api/admin/projects/{project_id}/quick-history/{snapshot_id}/restore-preview`: `snapshot_id: str = Path(min_length=1, max_length=64)`, required closed body `{}` (`RestorePreviewRequest`; every field refused), no query keys, response `RestorePreviewResponse` (`schemas/design_quick_restore.py`), `Cache-Control: no-store` on every success and coded refusal (an uncaught error is the app's generic 500, which carries no data). `BaselineRoute` caps this control body at 64 KiB, the policy-PUT cap. The dependency `control_scope` (named `restore_preview_scope` until S3b-1, which shares it) only authenticates (preflight read `BEGIN` → current token/admin → rollback) and yields an `AdminArchiveScope`; unlike `archive_scope` it takes no lease, slot or writer.
- `design_restore_preview_service.preview_restore(scope, snapshot_id, *, response=None) -> dict`; `resolve_quick_target(session, project_id, snapshot_id)`; `retirable_proposal_ids(session, project_id) -> tuple[int, ...]`; `proposal_set_digest(ids) -> str`; `REVIEW_SECONDS=600`, `MAX_RETIRABLE_PROPOSALS=5000`, `MAX_LIVE_REVIEWS=100`, `EXPIRED_REVIEW_BATCH=100`, `QUICK_ORIGINS=("scheduled","restore_protection")`.
- `design_restore_plan.build_restore_plan(session, *, current, target) -> RestorePlan(planned, tables, parking, logical_result_hash, contract_digest)` with `TablePlan(survivors, targets, obsolete, rebound)`; also `read_schema_inventory(connection)`, `effective_planned_design(current, target)`, `classify`, `plan_parking`, `check_parking`, `logical_result_hash(payload)`, `restore_contract_digest(inventory)`, `validate_id_map(connection, plan, id_map)`, `inverse_mapped_payload(payload, id_map)`; constants `RESTORE_CONTRACT_VERSION=1`, `PROPOSAL_RETIREMENT`, `PARK_PREFIX="__crf_c6_park_"`, `APPLY_PHASES`.
- `design_quick_capture_service.is_sqlite_busy(exc) -> bool`: the one busy/locked classifier, shared by the S2a unit and the review writer.

##### 3. Contracts

1. **Planner (S3a-1; never writes).** `build_restore_plan` requires an open driver transaction — the read snapshot that captured `current` — else RuntimeError; every schema and ID read shares it. The schema inventory fails closed with 500 `RESTORE_SCHEMA_UNSUPPORTED` unless: the ten registry tables have exactly the registry columns (none generated or hidden) with `id` alone as the rowid-alias primary key; no pk-origin or partial unique index exists; every unique index is project-scoped (`project_id`) or parent-scoped (`CHILD_PARENTS`) over design columns and has a parking rule; the single-column FK set equals the model FKs; the triggers on the ten tables plus `project_design_state` (table name matched case-insensitively) are exactly the fixed revision statements; no TEMP object exists; and the table/index DDL replays on a bare in-memory connection. The registry itself must match `TABLES` and the Project retained/restore column split.
2. **Effective graph and classification.** Planned = target values with the current Project `id`/`order_index` and `asset_references`, re-decoded through the C2 codec. A Project-id mismatch, or a planned graph that the retained provenance pushes over the codec limits, is 422 `RESTORE_PLAN_INVALID`, never a current-capture code; other codec errors propagate. Per table, S = same id (plus the same parent for `codelist_option|form_field|field|visit_form` and the same `form_id` for `visit_form`), T = every other target row, O = every other current row, rebound = T∩O. Form annotation strings must parse with the shared parser and stay byte-exact.
3. **Final-state and parking checks.** The planned graph loads into an in-memory replay of the live DDL, without triggers, using `INSERT OR ABORT` (overriding any live `ON CONFLICT REPLACE/IGNORE`), then `PRAGMA foreign_key_check`; any UNIQUE/CHECK/NOT NULL/FK failure is 422 `RESTORE_PLAN_INVALID` without values. Parking per unique scope: `order_index` below the minimum, `sequence` above the maximum, else the first string column to a `__crf_c6_park_<32hex>_<id>` sentinel, else a nullable `form_field.field_definition_id` to NULL; a changed `visit_form.form_id` is O+T, never parked. Changed S tuples and O non-leaf uniques need parking. The preview refuses (422) a reserved prefix already present in that column, int64 overflow, or a parked shape the column's CHECK/NOT NULL rejects. T IDs need int64 room above max(live same-table IDs, target keys), else 422.
4. **Hashes.** `logical_result_hash` is SHA-256 over canonical JSON `{restore_contract_version, design}` with every table sorted by logical id. `restore_contract_digest` binds the contract, snapshot-schema and codec versions, column roles, the Project column split, the parent map, leaf/non-leaf orders, apply phases, the park prefix, each scope's parking choice, `PROPOSAL_RETIREMENT` and the canonical schema inventory (table/index DDL, scopes, FKs, triggers); drift reads as stale at apply.
5. **Map checks and S3b handoffs.** `validate_id_map` is the pre-insert half: per table, the domain is exactly the T keys (plain ints) and the values are injective positive int64 IDs absent from the target keys and from live same-table rows (queried in chunks of 500), else 500 `RESTORE_MAP_INVALID`. `inverse_mapped_payload` rewrites a recapture's fresh IDs and numeric FKs to logical keys, then sorts by logical id. S3b owns: the post-insert half (unmapped final rows are reviewed survivors, the map range equals the inserted rows, the inverse recapture reproduces the bound hash); the ID-space recheck under its lock; listing inbound FKs from other tables under the lock (O-8); a replay-with-FKs sufficiency property test (O-1); refusing an `agent_operation` pointer into replaced rows; and explicit `OR ABORT` on every apply DML statement (S3a-1 LOW-3), so a live conflict clause can never hide a collision. Review rows are not durable evidence (supersede and the expired sweep delete them), so replay and unknown-outcome lookup use receipts; the review stores no target origin, so apply reads it from the immutable pinned target; and apply uses the same SQLite-time live predicate.
6. **Preview admission and phases.** Preflight auth → `c6_heavy_slot(wait_seconds=10)` (one per process, shared with S2 units and apply; bounded wait, see C6 H4) → `project_history_access` (shared lease, nonblocking) → read phase → view → writer; release writer → lease → slot on every path. A lease conflict or an expired wait is write-free 409 `BASELINE_BUSY`; the request is never stored or replayed. The read phase is one deferred `BEGIN`, always rolled back, in this order: reauthorize (current admin; a missing or recycled project is 404), resolve the target, read the proposal set, decode the stored target, capture the current design, read the revision tag, build the plan, check the advisory. Target and proposal refusals therefore precede any decode or capture. The C3 view runs with no transaction open; the writer never recomputes it.
7. **Target.** Only a same-project `design_quick_snapshot` with origin `scheduled|restore_protection`; the id must fullmatch `[0-9a-f]{32}` before any SQL. Nonhex (up to 64 characters), formal, foreign, ephemeral (`c6-current`/`c6-planned`) and missing references share one 404 `QUICK_SNAPSHOT_NOT_FOUND` after authorization; a same-project formal/quick id collision is 500 `BASELINE_INTEGRITY_FAILED`. Deliberate divergence: the S1b-4 quick DELETE answers a malformed id with its 422 ID validation, while this POST keeps every non-quick reference on the single 404 path (design §4). More than 64 characters is the route's 422.
8. **Proposals.** The set is the project's `agent_operation` ids matching `PROPOSAL_RETIREMENT` (`change_kind='shared_definition'`, `approval_state IN ('pending','approved')`, `after_fingerprint IS NULL`), expired rows and done previews included, in id order, read with `LIMIT 5001`. More than 5000 is 413 `RESTORE_PROPOSAL_LIMIT_EXCEEDED`, never truncated. The review stores the SHA-256 of the sorted-id JSON list and the count. Expired proposals still count. Deciding or applying one answers 410, and rows otherwise disappear only as foreign-key side effects (project purge, deleting the proposal's unplaced field definition, or deleting the user who issued its credential or approved it), none of which is an operator remedy. The remedy is the S3b-1 administrator step (contract "C6 S3b-1 Expired-Proposal Retirement", chosen by the human on 2026-12-03). It rejects long-expired proposals in audited batches and keeps the rows. Once the set is at most 5000, the project can be previewed again.
9. **DTO and budgets.** Fields: `restore_contract_version`, `project_id`, `target` (id, origin, capture_seq, created_at Z, source_revision, content_hash), `logical_result_hash`, nine `tables` counts (survivors/targets/obsolete/rebound, `DESIGN_TABLES` order), the complete `rebound` keys (table order, ascending key), `retirement_count`, fixed `exclusions` (`list_position`, `logo_and_files`, `owner_and_lifecycle`, `browser_local_layout_and_drafts`, `online_state`), `advisories` (`duplicate_project_name` when another unrecycled project has the planned name; never a rename), `comparison` and `review`. `comparison` is current → planned with literal roles and C3 summary/overall_summary/changes/forms/warnings, without C3 record metadata, the display `result_hash` or the uncaptured-layout warning (the exclusions cover it). Changes plus rebound keys count against the 20,000-item cap, and the whole DTO with a same-length review placeholder against the 8 MiB canonical cap; both are checked before pinning and fail with 413 `COMPARISON_LIMIT_EXCEEDED`, never truncated.
10. **Review writer.** One short `BEGIN IMMEDIATE`; SQLite busy there is write-free 409 `BASELINE_BUSY`. Then reauthorize, and recheck owner_id (NULL included), the target's presence and `(origin, content_hash)`, the revision tag (incarnation + revision, which project list-position and Logo writes also move) and the exact proposal-id tuple; any drift is 409 `RESTORE_REVIEW_STALE`, never a warning. Then delete the actor's own live review for this project (supersede; consumed or expired ones stay), count the remaining live reviews (100 or more is 409 `RESTORE_REVIEW_LIMIT_EXCEEDED`), delete at most 100 expired reviews of this project, earliest expiry first, insert and COMMIT. Live means `consumed_at IS NULL AND expires_at > CURRENT_TIMESTAMP`. The only DML is those two deletes and one insert, and any refusal rolls all of it back, the supersede included.
11. **Review credential.** The id is `uuid4().hex`; the token is `secrets.token_hex(32)`, returned once and stored only as its SHA-256 `token_hash`. Naive UTC `created_at` and `expires_at = created_at + 600 s` (Z in the DTO). The row binds project, actor, owner_id, target id/hash, source_revision, current hash, logical result hash, contract digest and proposal digest/count. The token is returned only after a confirmed COMMIT. Once `BEGIN IMMEDIATE` has succeeded, any DBAPI failure, COMMIT included, rolls back where possible and is 500 `RESTORE_REVIEW_FAILED` with no token; a non-busy failure while starting the writer has written nothing and propagates as the generic 500. Either way the client re-previews rather than retrying automatically. Logs carry project/review/target/actor IDs and the exception type only, never the token, hashes or design values.
12. **Busy scope.** `archive_scope` is unchanged; busy at its `BEGIN IMMEDIATE` remains the S1b generic 500. Each C6 writer converts busy at its own `BEGIN IMMEDIATE`: S2a units (`skipped_busy`), this review writer (409), the S3b-1 retirement writer (409), and S3b apply must do the same.

##### 4. Validation & Error Matrix

| Situation | Result (fixed message, no echoed values) |
|---|---|
| Missing/invalid token; non-admin | 401 (WWW-Authenticate kept) / 403, before path or DTO validation; invalid JSON syntax may precede auth, as in S1b |
| Invalid project id | 422 `项目编号无效` |
| `snapshot_id` over 64 characters; any body field; missing or non-JSON body | 422 `恢复预览请求格式不正确，请检查快照编号并提交空请求体` |
| Body over 64 KiB, declared or streamed / any query key / query over 4096 bytes | 413 `BASELINE_LIMIT_EXCEEDED` / 422 history-query message / 413 `BASELINE_LIMIT_EXCEEDED` |
| Lease or heavy-slot conflict | 409 `BASELINE_BUSY` (`项目留档正在读取、生成或清理，请稍后重试`) |
| Missing or recycled project, at read or writer | 404 `项目不存在或已回收` |
| Nonhex/formal/foreign/missing/ephemeral target | 404 `QUICK_SNAPSHOT_NOT_FOUND` (`快速快照不存在或不属于本项目`) |
| Same-project formal/quick id collision | 500 `BASELINE_INTEGRITY_FAILED` |
| More than 5000 retirable proposals | 413 `RESTORE_PROPOSAL_LIMIT_EXCEEDED` (`待失效的 Agent 共享定义变更提案超过 5000 条，不能预览恢复`) |
| Corrupt or foreign-payload target / unsupported codec version / target over a codec bound | 422 `SNAPSHOT_INVALID` / 409 `SNAPSHOT_SCHEMA_UNSUPPORTED` / 413 `SNAPSHOT_LIMIT_EXCEEDED` |
| Current capture fails | its own code unchanged (for example 413 `SNAPSHOT_LIMIT_EXCEEDED`) |
| Live schema outside the verifiable inventory | 500 `RESTORE_SCHEMA_UNSUPPORTED` (`当前数据库结构超出恢复计划可验证的范围，不能恢复`) |
| Planned graph fails constraints, parking, ID space, annotations or codec limits | 422 `RESTORE_PLAN_INVALID` (`恢复后的设计不满足当前约束或无法安全执行，不能恢复`) |
| More than 20,000 items or an 8 MiB DTO | 413 `COMPARISON_LIMIT_EXCEEDED` |
| SQLite busy at the review `BEGIN IMMEDIATE` | 409 `BASELINE_BUSY` (`项目正在写入，请稍后重新预览恢复`) |
| Owner/target/revision/proposal drift between phases | 409 `RESTORE_REVIEW_STALE` (`预览期间项目设计、负责人、目标快照或 Agent 提案已变化，请重新预览`) |
| 100 other live reviews | 409 `RESTORE_REVIEW_LIMIT_EXCEEDED` (`本项目同时有效的恢复审阅过多，请稍后再预览`) |
| Non-busy failure starting the review writer | generic 500, write-free, no token |
| DBAPI failure after the review writer began, COMMIT included | 500 `RESTORE_REVIEW_FAILED` (`恢复审阅结果未确认，未返回审阅凭据；请重新预览，不要自动重试`), no token |
| Invalid apply map (S3b caller) | 500 `RESTORE_MAP_INVALID` (`恢复编号映射不完整或与现有记录冲突，不能恢复`) |

##### 5. Good / Base / Bad Cases

Good: an administrator previews a scheduled snapshot and sees the current → planned differences, every rebound key, the retirement count and the exclusions, with a token valid for 10 minutes; a later design save, list or Logo change, owner change, target replacement or proposal-set change makes the review stale at its writer or at apply. Base: previewing a snapshot equal to the current design shows zero changes and still pins. Bad: compute C3 under `archive_scope`'s POST writer, resolve a formal or manual id, truncate the proposal set or the diff, return a token before COMMIT is confirmed, convert busy inside `archive_scope`, or let a live `ON CONFLICT REPLACE` clause swallow an apply collision.

##### 6. Tests Required

- `test_design_restore_plan.py`: every inventory refusal, S/T/O and rebound, parking choices and refusals, shadow constraint failures under conflict clauses, ID space, annotations, hashes and digest drift, map domain/range/collision, inverse mapping, no writes (`total_changes`, main/temp `schema_version`), the O-3 open-transaction guard and the O-6 planned-limit mapping.
- `test_design_restore_preview_api.py`: auth before path/DTO validation; closed body and query; the 64 KiB cap; project 404 in both phases; every resolver case (nonhex issuing no SQL); the proposal predicate per column and the 5000/5001 boundary; corrupt target; current-capture pass-through; plan refusals; DTO shape, order, exclusions and advisory without C3 metadata; item and byte budgets via patched module limits, with the item limit inclusive; transaction shape (compare before `BEGIN IMMEDIATE` and with no transaction open; DML exactly supersede, sweep, insert); drift per bound field, including list position, Logo and a same-id target replacement; supersede/cap/sweep semantics (consumed or expired own reviews survive the supersede, a cap refusal rolls the supersede back, the sweep takes the earliest expiries of this project only); UTC expiry; a hashed token returned once; busy, non-busy writer-start and COMMIT-failure handling; logs without token or hashes; lease/slot conflicts and release.
- `test_design_restore_preview_concurrency.py` (file-backed WAL): another connection can take the writer while the diff runs; a held writer gives write-free 409; an S2 cleanup unit keeps a reviewed target.
- `test_design_restore_preview_measurement.py`: opt-in `CRF_C6_S3A_MEASURE=1` with `-s` prints `C6_S3A_RESULT` lines (near-maximum bytes, near-maximum rows with 0/19,000 relabels, 5000 proposals): phase timings, writer hold, competing-writer wait, heap/RSS and large-JSON counts. This is synthetic evidence only; `stop` flags a hold or wait of 5 s or more for the human. Results are recorded with the task (`research/s3a-plan.md`).

##### 7. Wrong vs Correct

Wrong: run the preview through `archive_scope`, whose POST holds `BEGIN IMMEDIATE` while C3 compares up to 50,000 rows; or return the token and then commit. Correct: read `BEGIN` → plan and compare with no writer → short `BEGIN IMMEDIATE` recheck and pin → COMMIT → return the token. Wrong: a plain `INSERT INTO form ...` during apply, which a live `ON CONFLICT REPLACE` turns into a silent delete. Correct: `INSERT OR ABORT` for every apply statement, as the shadow check already does.

#### C6 S3b-1 Expired-Proposal Retirement

##### 1. Scope / Trigger

S3b-1 adds one current-admin POST. It rejects a project's long-expired Agent shared-definition proposals so that the restore's 5000-proposal cap (C6 S3a contract 8) can be met. The human chose this step on 2026-12-03.

Trigger: a new control API that writes private Agent state under a new audit reason. It changes no design, snapshot, status, revision, incarnation, fingerprint or file. Restore apply (S3b-2/3) and UI copy (S4) are separate work, and README/operator text waits for S4.

`design.md:58`'s "never … retire a subset" binds the restore itself; this separate step is a recorded design delta.

##### 2. Signatures

- `POST /api/admin/projects/{project_id}/quick-history/proposal-retirement`:
  - required closed body `{}` (`ProposalRetirementRequest`), and no query keys;
  - response `ProposalRetirementResponse` `{retired: 0..5000, remaining: 0..5001, proposal_count: 0..5001}` (`schemas/design_quick_restore.py`);
  - `Cache-Control: no-store` on every success and coded refusal;
  - `BaselineRoute` treats `/proposal-retirement` as a control suffix: the 64 KiB cap and its own 422 text;
  - dependency `control_scope`, shared with the preview: preflight authentication only.
- `design_proposal_retirement_service.retire_expired_proposals(scope, *, response=None) -> dict[str, int]`, with `RETIREMENT_MARGIN = timedelta(hours=2)`, `RETIREMENT_BATCH = 5000`, `COUNT_CAP = 5001` and `AUDIT_TOOL = "shared_change.expired_retire"`.
- Shared with the preview service:
  - `retirement_clauses()`, the SQL form of `PROPOSAL_RETIREMENT` (formerly `_retirement_clauses`);
  - `begin_writer(session, busy)` (formerly `_begin_writer`), where each caller supplies its own busy refusal.

##### 3. Contracts

1. **Admission.**
   - Order: preflight auth, then `project_history_access` (the shared lease), then one `BEGIN IMMEDIATE`.
   - There is no heavy slot, and `design.md:42` reserves the exclusive lease for apply and explicit deletion. So captures, previews and history reads never make the step busy; an exclusive removal (explicit deletion, later apply) does.
   - The writer then reauthorizes the current admin and the active project.
2. **Set.**
   - It is the project's rows matching `retirement_clauses()`, the restore set: `change_kind='shared_definition'`, `approval_state IN ('pending','approved')` and `after_fingerprint IS NULL`.
   - AND `expires_at IS NULL OR expires_at <= datetime.now() - 2 h`. This is the Agent module's naive local expiry clock: decide and apply treat NULL or `expires_at <= now` as expired.
   - The cutoff is a typed Core `DateTime` comparison.
3. **Margin.**
   - Rejection is terminal. Owner decide refuses a non-pending proposal, and shared apply refuses a rejected one, both before their expiry checks. Owner decide is the only writer of `approval_state`, and only from pending.
   - So 2 h only has to exceed clock corrections, and it bounds a proposal flood's restore lockout to about 2 h 10 min.
   - A host time-zone change shifts the Agent module's own expiry decisions the same way.
4. **Batch.**
   - Select up to 5000 `(id, credential_id)` in id order.
   - One guarded `UPDATE … SET approval_state='rejected', updated_at=CURRENT_TIMESTAMP WHERE <set> AND id <= <last selected>` must affect exactly the selected count.
   - One executemany then inserts one `AgentAuditEvent` per row (fields in §16).
   - Status, result, input, digests, `approved_by`, `approved_at`, `after_fingerprint` and `expires_at` stay unchanged.
   - When nothing matches, there is no UPDATE, no INSERT and no commit.
5. **Counts.** Both are read under the same writer, after the batch, through `LIMIT 5001`, so 5001 means more than 5000.
   - `remaining`: the long-expired rows still matching.
   - `proposal_count`: the whole restore set, unexpired rows included.
   - Operator loop: call again while `remaining > 0`, then preview once `proposal_count <= 5000`.
6. **Effects.** A preview still in flight goes stale at its review writer's proposal-id tuple recheck (S3a rule 10). An already pinned review keeps its proposal digest and is refused at S3b apply, which recomputes that digest.
7. **Failures and idempotence.**
   - Busy at the lease or at `BEGIN IMMEDIATE` is a write-free 409 `BASELINE_BUSY`.
   - Every DBAPI failure, from starting the writer through COMMIT, and a guard mismatch is 500 `PROPOSAL_RETIREMENT_FAILED` ("not completed or not confirmed"), rolled back where possible.
   - The step is monotone: calling again retires only rows that still match and reports the counts. It therefore needs no request id or receipt.
   - Logs: one INFO line with project id, actor id and the three counts; or one ERROR line, either for a DBAPI failure (project id, actor id, exception type) or for a guard mismatch (project id, selected and changed counts). Never usernames or values.

##### 4. Validation & Error Matrix

| Situation | Result (fixed message, no echoed values) |
|---|---|
| Missing/invalid token; non-admin | 401 (WWW-Authenticate kept) / 403, before path or DTO validation; as in S1b/S3a, the body cap and invalid JSON syntax may precede auth (fixed text, no write) |
| Invalid project id | 422 `项目编号无效` |
| Any body field; missing or non-JSON body | 422 `过期提案作废请求格式不正确，请提交空请求体` |
| Body over 64 KiB, declared or streamed / any query key / query over 4096 bytes | 413 `BASELINE_LIMIT_EXCEEDED` / 422 history-query message / 413 `BASELINE_LIMIT_EXCEEDED` |
| Exclusive removal lease held | 409 `BASELINE_BUSY` (`项目留档正在读取、生成或清理，请稍后重试`) |
| SQLite busy at `BEGIN IMMEDIATE` | 409 `BASELINE_BUSY` (`项目正在写入，请稍后重新作废过期提案`) |
| Missing or recycled project (writer reauthorization) | 404 `项目不存在或已回收` |
| Guard mismatch, DBAPI failure or COMMIT exception | 500 `PROPOSAL_RETIREMENT_FAILED` (`过期提案作废未完成或结果未确认，请重新执行以查看剩余数量`) |
| Nothing long-expired | 200 with `retired: 0`; no write |

##### 5. Good / Base / Bad Cases

Good: a project flooded past 5000 proposals is retired in batches of 5000 until `remaining` is 0, after which the preview works again.

Base: when nothing is long-expired, the step answers with zero `retired` and writes nothing.

Bad:
- deleting proposal rows, which breaks request-ID replay and the audit trail;
- retiring unexpired or recently expired proposals;
- comparing the cutoff through a raw string bind;
- taking the heavy slot or the exclusive lease;
- skipping the audit rows.

##### 6. Tests Required

- `test_design_proposal_retirement_api.py`:
  - auth before disclosure and the project 404;
  - the predicate per column, with counts;
  - the exact cutoff boundary under a frozen clock;
  - the 5000 batch by id with its remainder, and both caps at 5001;
  - exact effects, the raw `updated_at` text (SQLite `CURRENT_TIMESTAMP`), and audit fields carrying each row's own credential;
  - exactly one UPDATE and one INSERT after the single `BEGIN IMMEDIATE`, both counts before its one COMMIT, and a no-op with no DML and no COMMIT;
  - design state unchanged, and a pinned review going stale;
  - owner decide and agent apply answering 409 with a clock moved back;
  - the removal lease giving 409, and the slot and a reader not blocking;
  - writer reauthorization; a non-busy writer-start failure;
  - faults (guard, audit insert, COMMIT) rolling back, each with its one exact ERROR line;
  - log content; the closed body and query; the 64 KiB cap;
  - file-backed WAL busy at BEGIN.
- `test_design_proposal_retirement_measurement.py`: opt-in `CRF_C6_S3B_MEASURE=1` with `-s` prints one `C6_S3B_RESULT` line for a 5000-row retirement: an upper bound on the writer hold, and a competing writer's wait.

##### 7. Wrong vs Correct

Wrong: `text("… expires_at <= :cutoff")` with a whole-second datetime. The stored `…10:00:00.000000` sorts after the bound `…10:00:00`, so the boundary row survives. Correct: `AgentOperation.__table__.c.expires_at <= cutoff`, a typed bind.

Wrong: `DELETE FROM agent_operation …` to unblock restore. Correct: a guarded `UPDATE … approval_state='rejected'` with one audit row per proposal, keeping the rows.

#### C6 S3b-2a Restore Child-Column Indexes

##### 1. Scope / Trigger

This is a schema migration chosen by the human on 2026-12-03 after the D8 STOP (`research/s3b-plan.md`, "D8 Results"). Deleting parent rows made SQLite scan five unindexed FK child columns in full. For example, a restore that removes 4400 definitions held the writer for 43 s. There is no API, DTO or frontend change.

##### 2. Signatures

- `database._RESTORE_CHILD_FK_INDEXES` lists the five indexes:

  | Name | Table | Column |
  |---|---|---|
  | `ix_agent_operation_definition_id` | `agent_operation` | `definition_id` |
  | `ix_visit_form_form_id` | `visit_form` | `form_id` |
  | `ix_field_form_id` | `field` | `form_id` |
  | `ix_field_codelist_id` | `field` | `codelist_id` |
  | `ix_field_unit_id` | `field` | `unit_id` |

- `database._migrate_add_restore_child_fk_indexes(engine)` runs in `init_db()` right after `_migrate_add_performance_fk_indexes` and issues `CREATE INDEX IF NOT EXISTS` for each entry.

##### 3. Contracts

1. **Shape.** Each index is plain: non-unique, non-partial and single-column. On a design table, a single-column `UNIQUE` index or any partial `UNIQUE` index makes `read_schema_inventory` refuse every restore plan (`design_restore_plan.py:165-187`). A composite `UNIQUE` index passes only when it holds the table's scope column (`CHILD_PARENTS`, otherwise `project_id`) plus at least one more design column, as `uq_form_field` does.
2. **Restore inventory.** The four design-table indexes enter `SchemaInventory.index_ddl`, and therefore the restore contract digest. `agent_operation` is outside the ten tables, so its index is not bound. C6 restore is unreleased, so the digest change cannot stale a live review.
3. **Exports.** Full, user and project product copies carry the four design-table indexes, as VACUUM did. The Agent index is skipped together with its private table.
4. **Startup.** On an existing database, the first startup builds the indexes once while holding the writer. Later startups are no-ops.
5. **FK inventory (D9).** On the migrated schema, the only private FK into the nine dependent design tables is still `agent_operation.definition_id → field_definition.id`, which restore P6 handles.

##### 4. Validation & Error Matrix

| Situation | Result |
|---|---|
| Fresh or existing database | All five indexes exist after `init_db()` |
| `init_db()` rerun | No error, same shapes, exactly one index leading each of the five columns |
| A review pinned before the migration | The restore contract digest has drifted, so S3b-2b refuses it with 409 `RESTORE_REVIEW_STALE` |
| An FK into a design table with no index led by its column | The FK-coverage test fails |
| A new private inbound FK into a design table | The D9 test fails |

##### 5. Good / Base / Bad Cases

Good: a restore deleting thousands of definitions or forms finds each child row by index.

Base: an empty database gets the indexes at creation.

Bad: a `UNIQUE` variant, or a composite index whose leading column is not the FK.

##### 6. Tests Required

- `test_restore_child_indexes.py`:
  - plain single-column shapes;
  - an idempotent rerun with every index present and exactly one index leading each of the five columns;
  - the restore contract digest drifting across the migration, so a review pinned before it reads as stale (S3b-2b's contract-drift test pins the 409);
  - only the design-table indexes bound into the inventory;
  - every FK into the nine dependent design tables leading at least one index (D8's invariant, against a future FK or a later rebuild);
  - the D9 FK inventory on `init_db()`.
- `test_database_export_product_copy.py::test_should_carry_design_child_indexes_and_skip_the_private_agent_index`: the source holds all five indexes; full, user and project copies keep the four design-table indexes with identical DDL and drop the Agent one.
- `test_perf_fk_indexes.py`, the existing performance-index test, is unchanged.

##### 7. Wrong vs Correct

Wrong: `CREATE UNIQUE INDEX ix_field_form_id ON field(form_id)`, which turns every restore preview into 500 `RESTORE_SCHEMA_UNSUPPORTED`. Correct: `CREATE INDEX IF NOT EXISTS ix_field_form_id ON field(form_id)`.

#### C6 S3b-2b Restore Apply

##### 1. Scope / Trigger

S3b-2b adds the restore engine `design_restore_apply_service.apply_restore`. In one SQLite transaction it:
- replaces a project's design graph with a pinned S3a review's planned graph;
- stores the pre-state as a `restore_protection` quick snapshot;
- retires the reviewed Agent proposals;
- rotates the design identity, consumes the review and commits one durable receipt.

Trigger: a cross-table write engine that suspends the revision triggers (§17), writes private Agent state (§16) and adds durable receipts. Human decisions (D8, 2026-12-03): suspend the triggers inside the restore transaction, and reuse the reviewed plan only after a hash check. Not here: the HTTP route, receipt lookup/list and closed DTOs (S3b-3); the UI and README/operator text (S4).

##### 2. Signatures

- `apply_restore(scope, snapshot_id, *, review_id, token, request_id, response=None) -> dict` returns the receipt view `{request_id, committed_at, actor_username, target: {id, origin, content_hash}, protection: {id, content_hash}, resulting_revision, retired_proposals, detail}`. `committed_at` is naive UTC with microseconds and a `Z` suffix.
- `detail` is the stored `receipt_json`: compact sorted JSON, at most 4096 bytes, with closed keys `{receipt_version: 1, restore_contract_version, review_id, source_revision, protection_capture_seq, logical_result_hash, detached_pointers, tables}`. `tables` holds `{survivors, targets, obsolete, rebound}` counts for the nine `DESIGN_TABLES`. It carries identifiers, hashes and counts only.
- Receipt row: `design_restore_request` (S1a schema), unique per `(project_id, actor_user_id, request_id)`; its CHECKs bound ids, origin, counts and sizes.
- `input_hash` is the SHA-256 of compact sorted JSON `{project_id, review_id, snapshot_id, token_sha256}`. The token itself is never stored or logged.
- New helpers:
  - `design_revision_service.suspend_design_triggers(conn)` (§17);
  - `design_snapshot_service.read_project_design_payload(session, project_id)`, the raw payload, used only by the proof.
  - `design_snapshot_service.check_design_links(payload)`, the proof's forward-closure check (every non-NULL FK stays inside the project).
- Constants: `AUDIT_TOOL="shared_change.restore_retire"`, `PROTECTION_LABEL="恢复前保护"`, `RECEIPT_VERSION=1`, `OBSOLETE_NON_LEAF_ORDER=("field_definition","form","visit","codelist","unit")`.
- Owner detail route `GET …/agent-access/changes/{id}` now presents a NULL `definition_id` as 0, as the list already did.

##### 3. Contracts

1. **Admission.**
   - Order: `c6_heavy_slot(wait_seconds=10)`, then `project_history_removal(project_id)` (nonblocking), released in reverse order. An expired wait or a lease conflict is a write-free 409 `BASELINE_BUSY` (C6 H4).
   - The removal lease is exclusive: it refuses while another removal or any history reader holds the project, and a running preview is such a reader.
   - Previews, capture units and history reads that start during an apply are refused the same way.
   - Both are released on every path, after a final rollback.
2. **Read phase.** One deferred `BEGIN`, always rolled back, in this order:
   1. reauthorize (current admin, active project);
   2. replay lookup;
   3. review gate;
   4. resolve the target with the S3a resolver;
   5. binding recheck;
   6. capture current, whose `content_hash` must equal the review's `current_hash`;
   7. rebuild the plan from the decoded target, whose logical hash and contract digest must equal the review's;
   8. derive every write: parking values (one `uuid4` nonce per apply, inside the bounds the plan checked), changed survivor columns, T rows in logical-key order, changed Project allowlist columns and the encoded protection.
3. **Replay.**
   - In both phases, right after reauthorization: a committed `(project, actor, request_id)` with the same input hash returns its stored receipt.
   - A replay runs no review, target, proposal, space or design check and writes nothing. It therefore survives a deleted target or protection and an over-cap proposal set.
   - A different input hash is 409 `RESTORE_REQUEST_CONFLICT`.
   - Request ids are scoped per actor.
4. **Review gate.**
   - Lookup by id, project, actor and token hash.
   - A missing, foreign, wrong-token or other-target review is one 404.
   - A consumed or expired review is 409. Usable means `consumed_at IS NULL AND expires_at > CURRENT_TIMESTAMP`.
5. **Binding recheck (both phases).**
   - These must all equal the review: owner_id (NULL included), the target's content hash, the full revision tag, the retirable proposal count and sorted-id digest, and the contract digest of the live inventory. Otherwise 409 `RESTORE_REVIEW_STALE`.
   - More than 5000 retirable proposals is 413, with the apply wording.
   - A pinned target cannot disappear: the quick-history `snapshot_pin` trigger refuses its deletion while the review is live.
   - If that guard is ever missing, the review's `(project_id, target_id)` FK cascade deletes the review together with its target. The review gate then answers 404 `RESTORE_REVIEW_NOT_FOUND` before this recheck runs. The recheck's `target is None` branch is a defensive guard only.
6. **Writer.**
   - One `BEGIN IMMEDIATE` through `begin_writer`. Busy is a write-free 409 `BASELINE_BUSY`, raised with no exception context; any other start failure is 500 `RESTORE_APPLY_FAILED`.
   - Then, without autoflush: reauthorize, replay, review gate and binding recheck.
   - The in-lock capture must still equal `current_hash`, so even a silent change that fired no trigger reads as stale.
   - Free space must be at least `MIN_FREE_BYTES` (1 GiB) + 2 × the protection's stored bytes. Otherwise 507 `RESTORE_STORAGE_FULL`: nothing is written and no history is deleted.
7. **Protection.** `insert_quick_snapshot(…, "restore_protection", source_revision=<review source_revision>, creator=<admin id/username>, label="恢复前保护")`.
   - It is immutable like every quick row.
   - Its content hash equals the review's `current_hash` and becomes the receipt's `protection_hash`.
   - It is a valid restore target, so A→B→A works.
8. **Graph replacement.** Fixed order, each step exactly once:
   1. ID-space recheck under the lock (422 `RESTORE_PLAN_INVALID`).
   2. Fresh map: per table, the ascending T keys get `base+1…`, where `base = max(live max(id), max target key, 0)`.
   3. `validate_id_map` (500 `RESTORE_MAP_INVALID`).
   4. Inbound FK inventory over every table whose name does not start with `sqlite_`, into the nine dependent tables (O-8). The prefix is compared literally and case-insensitively; `LIKE 'sqlite_%'` would also skip legal names such as `sqliteaudit`. A composite FK, or one whose parent column is not `id`, is 500 `RESTORE_SCHEMA_UNSUPPORTED`.
   5. P6: refuse a foreign-project Agent pointer.
   6. Suspend the triggers (§17).
   7. P1: park.
   8. P2: delete O leaves.
   9. P3: insert T non-leaves in `NON_LEAF_ORDER`.
   10. P4: write the changed Project allowlist columns, then the S rows (`NON_LEAF_ORDER`, then `LEAF_ORDER`), grouped by changed column set (logical differences plus parked columns).
   11. P5: insert T leaves.
   12. Detach same-project Agent pointers (§16).
   13. P7: delete O non-leaves in `OBSOLETE_NON_LEAF_ORDER`.
   14. Retire the reviewed proposals (§16).
   15. Prove.
   16. Reinstall the triggers, and the contract digest must match again.

   Rules for every step:
   - DML is `INSERT OR ABORT` (every row lands or the statement raises), `UPDATE OR ABORT … WHERE id=?`, or `DELETE … WHERE id IN (SELECT value FROM json_each(?))`. Updates, deletes and the retirement update must touch exactly the expected rows.
   - FK values are mapped through the T map; S ids and project ids are never remapped.
   - Every delete first asserts that no live row in any inbound table points at the ids being deleted, so no CASCADE or SET NULL ever fires. A hit is 500 `RESTORE_APPLY_INVALID`.
   - Design rows' `updated_at` and other private timestamps are never written. New `field_definition`/`form_field` rows take their server defaults.
9. **Proof (S3a contract 5, post-insert half).**
   - Re-read the raw payload. It must be closed (`check_design_links`): every non-NULL FK points at a row of the same project. Without closure, an unmapped T link that lands on another project's reused id would read back as its own logical key.
   - Apply `inverse_mapped_payload`; `logical_result_hash` must equal the review's `result_hash`.
   - Per table, the map range must lie within the final ids, and the unmapped final ids must be exactly the reviewed survivors.
   - Otherwise, including any read or closure failure, 500 `RESTORE_APPLY_INVALID`.
10. **Commit.**
    - `rotate_project_design_identity`, then a guarded review consume (`consumed_at` in naive UTC; a lost race is 409 `RESTORE_REVIEW_UNUSABLE`), then the receipt insert (`resulting_revision` read after rotation), then one COMMIT.
    - If COMMIT raises, the answer is 500 `RESTORE_OUTCOME_UNKNOWN`. The client refreshes receipts instead of retrying.
    - Any other failure before COMMIT rolls back everything: graph, DDL, protection, retirement, rotation and consume. The answer is the coded refusal, or else 500 `RESTORE_APPLY_FAILED`.
11. **No deletion of files or history.** The engine never removes files or quick/formal history rows; cleanup stays with S2 and S1b-4.
12. **Logs.**
    - One INFO line per success: project, request, target, protection and actor ids, plus the retired and detached counts.
    - One INFO line per replay.
    - One ERROR line with the code for a coded refusal at 500 or above (`Restore refused … code=…`).
    - One ERROR line with the exception type for an uncoded failure, or for an unknown outcome, which is never logged twice.
    - No ERROR line for a 4xx refusal.
    - Never the token, hashes or design values.
13. **S3b-3 handoff.**
    - The route validates `request_id` (32 lowercase hex), `review_id` and `token` in its closed DTO before calling. The engine only relies on the receipt CHECKs as a last line, where an invalid id rolls back as 500 `RESTORE_APPLY_FAILED`.
    - The route also owns `Cache-Control: no-store`, receipt lookup/list and the final measurement. Delivered in "C6 S3b-3 Restore Route, Receipt Lookup and List" below; the receipt view and the request-identity statement moved, unchanged, into `design_restore_receipt_service.py`.

##### 4. Validation & Error Matrix

| Situation | Result (fixed message, no echoed values) |
|---|---|
| Removal lease, reader or heavy slot held | 409 `BASELINE_BUSY` (`项目留档正在读取、生成或清理，请稍后重试`) |
| Not an admin / missing or recycled project, in either phase | 403 / 404 `项目不存在或已回收` |
| Committed request with the same input | the stored receipt; no check, no write |
| Same request id, different input | 409 `RESTORE_REQUEST_CONFLICT` (`该恢复请求编号已用于另一次恢复，未执行本次恢复`) |
| Unknown, foreign, wrong-token or other-target review | 404 `RESTORE_REVIEW_NOT_FOUND` (`恢复审阅不存在或不属于当前管理员，请重新预览`) |
| Consumed or expired review | 409 `RESTORE_REVIEW_UNUSABLE` (`恢复审阅已使用或已过期，请重新预览后再确认`) |
| Owner, target, revision, proposal set, contract, current hash or planned hash drift | 409 `RESTORE_REVIEW_STALE` (`确认前项目设计、负责人、目标快照或 Agent 提案已变化，请重新预览`) |
| More than 5000 retirable proposals | 413 `RESTORE_PROPOSAL_LIMIT_EXCEEDED` (`待失效的 Agent 共享定义变更提案超过 5000 条，不能执行恢复`) |
| SQLite busy at the apply `BEGIN IMMEDIATE` | 409 `BASELINE_BUSY` (`项目正在写入，请稍后重新确认恢复`) |
| Free space below 1 GiB + 2 × protection | 507 `RESTORE_STORAGE_FULL` (`数据库所在磁盘空间不足，未执行恢复，也未删除任何历史记录`) |
| No int64 room for T ids under the lock | 422 `RESTORE_PLAN_INVALID` |
| Invalid apply map | 500 `RESTORE_MAP_INVALID` |
| Composite or non-`id` inbound FK; reinstalled schema drift | 500 `RESTORE_SCHEMA_UNSUPPORTED` |
| Live inbound reference to a deleted row, foreign Agent pointer, rowcount or retirement mismatch, failed proof (including a final FK that leaves the project) | 500 `RESTORE_APPLY_INVALID` (`当前数据无法安全执行这次恢复，未做任何修改`) |
| Any other failure before COMMIT, including a non-busy writer start | 500 `RESTORE_APPLY_FAILED` (`恢复未完成，未做任何修改；请刷新恢复记录确认后再决定是否重新预览`) |
| COMMIT raises | 500 `RESTORE_OUTCOME_UNKNOWN` (`恢复结果未确认；请刷新恢复记录查看是否已完成，不要自动重试`) |

##### 5. Good / Base / Bad Cases

Good: an administrator confirms a pinned review. The design returns to the snapshot's values, with fresh ids for re-added rows. The pre-state becomes a new `restore_protection` snapshot that can itself be restored. The pinned proposals are rejected with audit rows, and the same request replays its receipt.

Base: a target equal to the current design still stores a protection, rotates the identity and consumes the review.

Bad:
- applying a plan computed at confirm time instead of the reviewed one;
- letting a live `ON CONFLICT REPLACE` clause or an FK action delete or null rows silently;
- dropping triggers with `IF EXISTS`;
- trusting a proof recapture without checking that its links stay inside the project;
- rotating before the proof;
- reporting success before COMMIT is confirmed, or retrying an unknown outcome automatically;
- nulling another project's Agent pointer.

##### 6. Tests Required

- `test_design_restore_apply.py` (69), shared fixtures in `restore_apply_helpers.py`:
  - the outcome: triggers byte-exact, revision +1 with a new incarnation, protection fields and immutability, receipt row and view;
  - a no-op restore that still rotates;
  - replay after target or protection deletion and with over-cap proposals; request conflict; actor-scoped ids;
  - the review 404/409 cases;
  - staleness before the read phase and between phases: per bound field, per design table, and a silent trigger-free change;
  - the 413 apply wording; reauthorization 403/404; admission 409 for removal, reader and slot; the non-busy writer start;
  - the free-space boundary (one byte short gives 507, the exact reserve passes);
  - a fault after each of 15 steps rolling back to the exact prior state; an altered reinstall; a COMMIT failure;
  - no file or history deletion call;
  - a closed receipt detail of at most 4096 bytes;
  - deleting the admin keeps receipts and audits;
  - A→B→A;
  - the single INFO line.
- `test_design_restore_apply_graph.py` (40):
  - parking shapes (below min, above max, a sentinel with one shared nonce, null for a definition swap);
  - visit-form rebind; fresh ids for re-added instances, allocated under the lock; int64 exhaustion;
  - a forged map; a skipped map entry and survivor drift caught by the proof; an unmapped link landing on another project's reused id, caught by the closure check;
  - design-row timestamps left to the database;
  - inbound reference refusal (including an unregistered table named `sqliteaudit`) and the allowed delete; a composite and a non-`id` FK;
  - a foreign Agent pointer; detachment with owner views showing 0, plus Agent replay and rejection;
  - retirement fields and audit rows;
  - CHECK boundary values; annotation bytes; the Project allowlist;
  - the O-1 property test: 16 seeds × 14 mutation operations, asserting the proved hash, `foreign_key_check` and the triggers.
- `test_design_restore_apply_concurrency.py` (3, file-backed WAL):
  - a held writer gives a write-free 409;
  - the apply holds the writer and refuses a preview during its DML;
  - an apply during a preview is refused, and the preview still pins.
- `test_design_restore_apply_guards.py` (23), for rechecks an ordinary apply never trips:
  - a trigger-free change refused in the read phase before any writer;
  - a rebuilt plan whose result hash or contract digest no longer matches;
  - a same-size proposal set swapped between the phases;
  - a target changed behind its guard between the phases. A rehash is 409 `RESTORE_REVIEW_STALE`. A deletion takes the review with it through the FK cascade, so it is 404 `RESTORE_REVIEW_NOT_FOUND`. Neither writes;
  - schema drift left after the trigger reinstall;
  - a review used up before its consume;
  - a request committed between the phases: same input replays, other input conflicts;
  - reauthorization before a replay, in the read phase and in the writer; a non-limit proposal read error passing through unchanged;
  - update, delete and retirement statements that miss an expected row;
  - a missing revision trigger aborting the suspension (no `IF EXISTS`);
  - the log lines: the replay INFO, the type of an uncoded failure, an unknown outcome logged once, the code of a coded server refusal, and no ERROR for a client refusal.

##### 7. Wrong vs Correct

Wrong: build a fresh plan at confirm time and apply it; the administrator would replace the graph with one never reviewed. Correct: rebuild under the read snapshot, require the reviewed current hash, logical result hash and contract digest, and require the in-lock capture to equal the reviewed current hash before the first write.

Wrong: `DELETE FROM unit WHERE id IN (…)` and let `field.unit_id ON DELETE SET NULL` quietly rewrite survivors. Correct: assert that no live row points at the ids first, then delete with an exact rowcount.

Wrong: `DROP TRIGGER IF EXISTS` during apply, which hides a missing trigger. Correct: a plain `DROP TRIGGER`, so a missing one aborts the transaction.

#### C6 S3b-3 Restore Route, Receipt Lookup and List

##### 1. Scope / Trigger

S3b-3 puts the S3b-2b engine behind the administrator API:
- one current-admin control POST that applies a pinned review;
- an actor-bound receipt lookup and a project receipt list (`design.md:42`, `:52`);
- a receipt link on quick protection details.

Trigger: a control API whose body carries a one-time credential, durable outcome discovery, and the §17 refusal of frozen browser seeds after rotation. Not here: the UI and README/operator text (S4). S3b-3 changes no frontend code. Final measurement results live in `research/s3b-plan.md` ("S3b-3 Progress").

##### 2. Signatures

- `POST /api/admin/projects/{project_id}/quick-history/{snapshot_id}/restore` → 200 `RestoreReceipt`.
  - Closed body `RestoreApplyRequest {review_id: 32 lowercase hex, token: 64 lowercase hex, request_id: 32 lowercase hex}`.
  - `snapshot_id` is a bounded `str` (1–64), as for the preview, so any non-quick reference reaches the review gate's one 404.
  - `control_scope` does the preflight only; `apply_restore` owns the lease, the slot and both transactions.
- `GET /api/admin/projects/{project_id}/quick-history/restores/{request_id}` → 200 `RestoreReceipt`; `request_id: OpaqueId`; `archive_scope` (shared lease, one coherent read).
- `GET /api/admin/projects/{project_id}/quick-history/restores?limit=&before=` → 200 `RestoreReceiptList {items, total, limit, next_before}`. `limit` is 1–100 (default 20); `before` is 1 to 2^63−1.
- Quick detail (`GET …/design-history/{record_id}`, `QuickHistoryDetail`) gains `restore_receipt: RestoreReceiptItem | null`.
- `services/design_restore_receipt_service.py`:
  - `receipt_view(row)` and `request_statement(project_id, actor_user_id, request_id)`, shared by the engine's replay, its receipt read-back and the lookup;
  - `find_receipt(scope, request_id)`, `list_receipts(scope, limit, before)`, `protection_receipt(session, project_id, protection_id)`.
- DTOs (`schemas/design_quick_restore.py`): `ReviewToken`, `RestoreOrigin`, `RestoreApplyRequest`, `ReceiptTarget`, `ReceiptProtection`, `ReceiptTableCounts`, `ReceiptDetail` (closed keys; `tables` holds exactly the nine design tables), `RestoreReceipt`, `ReceiptProtectionState`, `RestoreReceiptItem`, `RestoreReceiptList`.
- Router: `RESTORE_APPLY_SUFFIX = "/restore"` joins `CONTROL_REFUSALS`, so the apply body has the 64 KiB control cap and its own refusal text.

##### 3. Contracts

1. **Apply order.**
   - The 64 KiB cap (413) and JSON decoding (422) may precede authentication, as for S1b/S3a, because FastAPI decodes JSON before it resolves dependencies.
   - Then `control_scope` (401/403 before any disclosure), the closed body and path (422 with the fixed control refusal), the query refusal (`_history_query(request, set())`), and `apply_restore`.
2. **One receipt document.**
   - A fresh apply, its replay and a lookup return the same `RestoreReceipt`, with status 200.
   - Every response carries `Cache-Control: no-store`. No `X-CRF-Design-Revision` header: the new tag lives only in `resulting_revision` (§17).
   - Receipts live as long as the project. `ReceiptDetail` accepts only version 1 today; a later receipt or restore-contract version must keep reading version 1, or lookups of old receipts become uncoded 500s.
3. **Lookup.**
   - Bound to `(project, current admin, request_id)`. Another admin's request, another project's request and a request that never committed are one 404 `RESTORE_REQUEST_NOT_FOUND`.
   - While an apply holds the exclusive removal lease, an authorized lookup gets 409 `BASELINE_BUSY`. While an apply of the project is admitted but still waiting for the heavy slot, a lookup without a committed receipt gets the same 409 (C6 H3/H4 section, rule 9).
   - A 404 means "not committed". Neither a 404 nor a transport failure authorizes an automatic reapply.
4. **List.**
   - Every current admin sees all of the project's receipts.
   - Order: receipt id descending, which is commit order. It equals the protection-sequence order while protections exist and stays defined after they are deleted.
   - Keyset paging: `before` is an exclusive receipt-id bound; `next_before` is the last item's id when more rows exist, otherwise null. `total` counts the project's receipts.
   - Items: `{request_id, committed_at (Z), actor_username, target {id, origin, content_hash}, protection {id, retained}, resulting_revision, retired_proposals}`. `retained` says whether the protection snapshot still exists in the project.
5. **Protection link.** A quick detail's `restore_receipt` is the list item of the receipt whose `protection_id` is that snapshot, or null. Formal detail is unchanged.
6. **Unknown outcome.** On 500 `RESTORE_OUTCOME_UNKNOWN` the engine attempted COMMIT exactly once. Only lookup and list resolve it: 200 with the receipt if it committed, 404 if it did not. The route never retries.
7. **Old browsers (§17).**
   - After a restore, the owner's pre-restore tag gets 409 `STALE_STATE` from core writers (full tag) and from identity-only management writers (the incarnation rotated).
   - A tag read after the restore equals `resulting_revision` and writes normally.
   - The existing RWG frontend handling classifies these 409s (`TARGET_CHANGED` for management writes).
8. **Data.** The route adds no log line. The token is never stored, logged or echoed. Responses carry ids, hashes, counts and the admin username only.

##### 4. Validation & Error Matrix

| Input/state | Result (fixed message, no echoed values) |
|---|---|
| Anonymous / invalid bearer / non-admin | 401 / 401 / 403, no `code` |
| Missing or recycled project | 404 `项目不存在或已回收`, no `code` |
| Apply body with an extra, missing or non-string field, a wrong length or case, non-hex text, or array/null/empty/malformed JSON; `snapshot_id` over 64 characters | 422 `恢复确认请求格式不正确，请检查审阅编号、确认凭据和请求编号` |
| Apply body over 64 KiB; query string over 4096 bytes | 413 `BASELINE_LIMIT_EXCEEDED` |
| Any query on apply or lookup; an unknown or duplicate list parameter | 422 `历史查询参数无效，请检查分页或筛选范围` |
| List `limit` outside 1–100, `before` outside 1 to 2^63−1 or not an integer; a malformed lookup `request_id` | 422 `留档请求格式不正确，请检查编号、标签、备注和确认项` |
| Lookup of another admin's, another project's or an uncommitted request | 404 `RESTORE_REQUEST_NOT_FOUND` (`没有找到这次恢复的完成记录（未提交或不属于当前管理员）；请勿自动重试，需要时请重新预览后再确认`) |
| Lookup or list while an apply holds the removal lease | 409 `BASELINE_BUSY` |
| Engine refusals | unchanged from the S3b-2b matrix |

##### 5. Good / Base / Bad Cases

Good: an administrator confirms and the browser loses the response. The same administrator, or a UI that has cleared its memory, finds the receipt through the list or its own request id, and nothing is applied twice.

Base: a deleted protection keeps its receipt, and the list reports `retained: false`.

Bad:
- retrying an apply after a 500 or a transport error;
- reading a lookup 404 as permission to reapply;
- echoing the token, or letting one administrator look up another's request;
- returning the new tag in a header that a browser cache adopts.

##### 6. Tests Required

- `test_design_restore_apply_api.py` (68, `init_db()` schemas through `restore_apply_helpers`):
  - authorization before disclosure on all three routes (no `code`, no-store, no write); a missing or recycled project;
  - 15 closed-body refusals, the exact 64 KiB cap and one byte over (both no-store), an over-long path, any query and an over-long query on apply and lookup;
  - one review 404 for a wrong token, review, actor or target, or a non-quick reference;
  - the success receipt equal to the stored row, with no revision header; replay without a second apply; request conflict; removal and slot busy;
  - an unknown outcome with a lost and with a durable COMMIT: one attempt, a no-store 500, then lookup 404 or 200;
  - lookup equality, actor and project binding, malformed ids; busy lookup and list, with the owner still 403;
  - the list across two admins sharing one request id (A→B→A); keyset pages whose request ids and wall clock do not follow commit order, an exactly full page, default 20 and maximum 100; `retained` mixing a deleted and a kept protection; the protection link;
  - core and management writers refusing the pre-restore tag; a reload whose tag equals `resulting_revision`, which both writer kinds accept;
  - no log line from the router or the receipt reader, exactly one engine line, and the token in no log record or response.
- `test_design_restore_apply_measurement.py` (opt-in `CRF_C6_S3B_MEASURE=1`, `pytest -s`): the real preview and apply on file-backed WAL `init_db()` schemas with the production pragmas; the seven reachable D8 shapes × 3 runs with 5000 retirable proposals; a cold writer and a competing-writer probe. It asserts a verified eviction (`cold`; a warm writer would understate the hold) and outcomes only (5000 retired, `foreign_key_check` clean, the other project untouched, rotation, row count), and prints timings with a `stop` flag at 5 s. `hold_s` spans the whole COMMIT call, including SQLite's passive WAL auto-checkpoint after the write lock is released, so it is an upper bound; `probe_longest_s` is the contention a competing writer saw.

##### 7. Wrong vs Correct

Wrong: the UI answers a lookup 404 with "apply again". Correct: 404 means not committed; the administrator decides, and a new confirmation needs a usable review.

Wrong: look receipts up by `request_id` alone, so one administrator can read another's outcome or seem to own it. Correct: `(project, actor, request_id)` through the same `request_statement` that the engine's replay uses.

#### C6 S4a-1 Read Host

##### 1. Scope / Trigger

The existing administrator history host consumes the accepted S1b composed list and quick detail only. Keep formal capture/request/original/delete and comparison behavior (comparison selection changed at S4b-2, see C6 S4b-2 below); no backend/useApi/App/Admin/preview changes or new worker/control. Other S4 policy/status/cleanup/quick deletion/repair surfaces remain separate work.

##### 2. Signatures

`useDesignBaselines(active)` reads `/design-history?limit=20&offset=…`, exposes `formalTotal/quickTotal`, and sends quick detail to `/design-history/{id}`; formal detail retains `/design-baselines/{id}`. Pure frozen `HISTORY_ORIGIN_LABELS` and `historyCapabilityLabel(record)` exports in `useDesignBaselineComparison.js` serve both components; at S4a-1 they did not change comparison query/report selection (C6 S4b-2 below later routes the comparison by kind and keeps the report formal-only).

##### 3. Contracts

Preserve server order, not a client timeline: formal first, quick capture-sequence descending. Counts come from the full server response, not the page. Before publishing a list, require an items array and every row's exact selected project and `formal_pair|data_only` kind. Before quick-detail publication, match requested ID, selected project, data_only kind and a nonnull nonarray object snapshot. Check uninterrupted current scope/ticket before validation/publication. No old-list fallback, client re-sort or retry. Quick rows offer view and, since S4b-1, explicit deletion (C6 S4b-1 below); details disclose origin/sequence/stored+expanded bytes/canonical+restorable hashes and automatic-width design preview, never layout/artifact/original/Logo/attachment claims. Display no-producer/no-restore and list-metadata-not-integrity caveats; actual quick lists may be empty. Formal operations remain unchanged; comparison options were formal-only at S4a-1 and admit quick records since S4b-2 (C6 S4b-2 below).

Pointer (S4a-2): the no-producer caveat is superseded by the S4a-2 F-1 copy (C6 S4a-2 below); "仅供只读查看"/view-only quick rows changed at S4b-1 (C6 S4b-1 below) and the no-restore wording at S4c-2b.

##### 4. Validation & Error Matrix

| Input/state | Result |
|---|---|
| Foreign/unknown-kind/malformed list; mismatched quick detail |Safe local error; reject new page/detail, retain old list, no fallback/retry or mutation |
| Current401/403 |Existing auth handling clears sensitive state and both counts |
| Current404/409/500 |Safe request error, old list retained, no automatic request |
| Project A→B→A, KeepAlive leave, auth/token generation or disposal before settlement |Discard late success/error/follow-up; existing reset paths clear sensitive state |

##### 5. Good / Base / Bad Cases

Good: backward quick timestamps still display server sequence order, protection is labeled, quick offers no originals. Base: zero quick records does not claim an automatic job ran. Bad: mark newest wall time verified, let quick use formal download/delete or comparison controls (S4b-1/S4b-2 add quick-specific deletion and composed comparison, never the formal ones), keep foreign page rows or revive departed detail.

##### 6. Tests Required

Host mounts cover mixed order/counts/paging/actions, quick hashes/automatic preview/no storage writes, malformed project/kind/detail rejection, no retry/fallback,401/403reset,404/409/500retention and late list/detail across project/auth/KeepAlive/disposal. Label node tests preserve vocabulary/immutability. Keep existing formal assertions; comparison spec changes only its real-host list mock to the new URL/required DTO fields, never shared fixtures/assertions. Test KeepAlive DOM continuity, not Object.is between distinct VTU wrapper.vm proxies; keep the Vue warning/clock gates. Comparable full coverage/lint/build and separately labeled browser evidence remain required; mounts are not live-browser acceptance.

##### 7. Wrong vs Correct

Wrong: fall back to formal GET when composed data fails validation, expose quick Word actions, or reinterpret empty quick history as a completed job. Correct: fail closed under the same project/lifetime/session ticket, preserve formal-only actions and the formal comparison endpoint/report (S4b-2 adds composed comparison for quick sides), and truthfully preview validated quick design with automatic widths only.

#### C6 S4a-2 Status, Policy and Cleanup-Preview Host

##### 1. Scope / Trigger

The S4a-1 host gains the truthful producer copy (F-1), a global collapsible automatic-snapshot status card with the file-policy editor, and a per-project read-only cleanup preview. Trigger: new frontend consumers of the accepted S1b/S2 status, policy and cleanup-preview DTOs plus a policy write path. No backend/useApi/App/Admin change and no automatic request. Quick deletion, mixed comparison, receipts, restore and repair remain separate S4b/S4c work.

##### 2. Signatures

- `quickHistoryLabels.js` (pure): frozen `QUICK_CAPTURE_LABELS`(12)/`QUICK_CLEANUP_LABELS`(4)/`QUICK_CLEANUP_REASON_LABELS`(4)/`QUICK_ROUND_LABELS`(4)/`QUICK_LIFECYCLE_LABELS`(3)/`QUICK_VERIFICATION_LABELS`(3)/`QUICK_EXCLUSION_LABELS`(2); `codeLabel(labels, code, empty='无记录')`; `formatExactBytes`, `formatDecimalMegabytes` (digit shift, 1 MB = 1,000,000 bytes, exact to 2^53−1), `formatQuotaBytes`; `readPolicyInteger`, `policyForm`, `buildPolicyBody(form) -> {body|null, errors}`, `isPolicyResponse`, `samePolicy`, `policyTightens`, `describePolicy`, `describeUnmet`, `describeOrigin`; `MAX_POLICY_INTEGER = Number.MAX_SAFE_INTEGER`.
- `useQuickHistoryControls.js`: `QUICK_STATUS_PAGE_SIZE = 20`; `useQuickHistoryStatus(activeRef, onAccessLost)` returns the status/editor refs (including `summaryUnconfirmed` and the computed `saveBlocked`, which both the save button and the `savePolicy` guard use) plus `toggle/load/openEditor/closeEditor/savePolicy/rereadPolicy`; `useQuickCleanupPreview({projectId, active}, onAccessLost) -> {preview, loading, error, load}` (one options object instead of the plan's positional arguments).
- `QuickHistoryControls.vue` (prop `active`) and `QuickCleanupPreview.vue` (props `projectId`, `active`) both emit `access-lost`. `DesignBaselinesView.vue` mounts the card after the top alert and `<QuickCleanupPreview v-if="projectId" :key="projectId">` after history paging; both events call `loseArchiveAccess()`, which clears `projectId` and `projects`.
- Requests, all through `api`: `GET /api/admin/quick-history/status?limit=20&offset=(page−1)·20`, `GET|PUT /api/admin/quick-history/policy`, `GET /api/admin/projects/{id}/quick-history/cleanup-preview`.

##### 3. Contracts

- **F-1 copy** (static): quick records come from the server's background automatic-snapshot task (about every 5 minutes while it runs) and hold design data only; this page shows them read-only and does not yet offer restore (superseded at S4b-1: the page also deletes single quick records, see C6 S4b-1); live state is in the global card. Formal-pair, exchange-file and manual-archive sentences stay.
- **Card.** Collapsed by default: no request and no status content. Expanding sends exactly one status GET; refresh and paging are explicit. Publication requires the uninterrupted lifetime/session/active/expanded scope, the newest ticket, then a shape check (boolean `automatic_capture_available` and `round.recorded`, valid policy, `items` rows with safe-integer `project_id` and both origins, safe-integer `total`). It never reopens or re-reads by itself.
- **Display.** The live line uses `automatic_capture_available` only ("在本服务进程中运行" / "未在本服务进程中运行", i.e. the loop, not the process); not running means no automatic capture or cleanup. The round line reads "尚无轮次记录" when unrecorded, otherwise label + UTC time, with the caveat that a row is not proof of success. Rows show `recorded` ("尚无记录"), capture/cleanup/reason labels, `checked_at`/`last_captured_at`/`last_capture_seq` ("无记录" when null), per-origin count + exact bytes (decimal MB) + past-age count ("不适用" when null) and `active_pins`. Unknown codes render "其他（code）"; null never renders as success. `skipped_changed`/`changed` read as a design **or** project-state change (revision, lifecycle, owner or latest identity).
- **Policy editor.** Opened from the displayed `status.policy`. Text inputs parse strict decimal integers 1..2^53−1 (no sign, leading zero, exponent or full-width digit) so exact values survive. Days are always required (complete rules even when disabled); enabled size requires bytes; disabled size sends the parsed bytes or null. The size rule is labelled "存储上限": it counts stored (compressed) bytes of scheduled rows only, not expanded bytes. The 300 s interval is not editable.
- **Tightening confirmation** (accepted deviation from the plan): newly enabling a rule, fewer days, lower bytes, or no baseline requires `ElMessageBox.confirm` ("收紧保留策略", "保存并收紧"/"返回修改") first; its text says more scheduled snapshots *may* be deleted from the next round. Normally the body is compared with the displayed `status.policy` ("新策略比当前显示的策略更严格"). In the unknown-outcome editor below, the page compares the body with every policy it has read: the post-settlement `serverPolicy` reading and `status.policy`, which a later 刷新状态 may have refreshed. Any tightening asks ("此前的保存结果未确认；新策略比页面上已读取到的策略更严格"), and so does a missing reading ("未能确认服务器当前策略，新策略可能更严格"). A stale pre-save summary can only add a confirmation, never remove one. Cancel keeps the input and sends nothing; a confirmation accepted after the page was reset sends no PUT and, while still mounted, warns "确认期间本页已重置，保存请求未发送，策略未保存" (nothing after unmount).
- **Save.** `saving` admits one PUT and is cleared only by that request's `finally`; `reset()` never clears it, so collapse and reopen cannot start a concurrent PUT. Saves and reads are mutually exclusive: `saveBlocked` (`!editing || !draft.body || saving || loading || rereading || (summaryUnconfirmed && !saveUnknown)`) refuses a save while a status read or a manual server-policy re-read is in flight, or while the summary is marked outside the unknown-outcome editor (below). Refresh, paging and manual re-read are disabled while `saving`.
  - 200 whose body passes `isPolicyResponse` and `samePolicy` with the sent body: first invalidate any in-flight status read (`statusTicket += 1`, `loading = false`) so an older read cannot restore the previous policy, then replace `status.policy` immutably, clear the summary mark and close the editor.
  - 401/403: reset and `access-lost`.
  - Other 4xx (422, pre-auth 400/413): definite refusal "策略未保存：…", input kept, no GET.
  - 5xx, status-less transport/parse failure, or a malformed/mismatched 200: unknown outcome. Mark the summary (below), warn, keep the input, invalidate every earlier policy read (`policyTicket += 1`, clear the shown reading) and send exactly one GET after the PUT settled; show it separately as "服务器当前读取到的策略", never copied into the form or summary. Further reads are manual, disabled while saving, and block saving while in flight. Never an automatic PUT. An explicit re-save stays possible in this editor (tightening judged as above); 取消编辑 discards the reading but keeps the mark, so editing again needs a successful 刷新状态 first. The paragraph and note say "此前的保存结果未确认", because a later re-save in the editor may itself be definitely refused.
  - A PUT that settles after its scope ended (collapse, deactivation, auth/storage/session change) publishes nothing. While the composable is still mounted, a definite 4xx refusal shows "策略保存请求返回前本页已重置；服务器拒绝了该请求，策略未保存：…" without marking; any other settlement shows one neutral warning "策略保存请求返回前本页已重置，未确认是否已保存；请展开「自动快照状态（全局）」或点击「刷新状态」，核对服务器当前策略". After unmount nothing is shown.
  - **Summary mark.** An unknown outcome, or a non-refusal settlement after a reset while the card has been re-expanded, means the summary may predate that save. `summaryUnconfirmed` marks it with a `role="status"` note containing "此摘要可能早于该保存": in the unknown-outcome editor it points to the reading or 刷新状态; otherwise it says editing and saving wait for 刷新状态, and 编辑策略 and save are disabled, with code guards in `openEditor` and `saveBlocked`. The mark records the current `statusTicket`. Only a successful status read issued afterwards (ticket greater than the recorded one: 刷新状态 or paging), a confirmed 200, or `reset()` clears it; a read already in flight does not. An editor already open keeps its input, and after the refresh the tightening check compares against the refreshed policy.
  - Last writer wins; a running loop applies a saved policy from its next round, a stopped loop applies nothing.
- **Cleanup preview.** Rendered only for a selected project and keyed by it; reads only on button click. Publication requires current lifetime/session/active/project, the newest ticket and a shape check (exact `project_id`, string `evaluated_at`, valid `policy`, boolean `automatic_cleanup_available`, both origins, `limits_unmet`, `full_plan`, `next_batch`). It shows every DTO field with exact bytes, including "依据的保留策略" (age and size lines of the policy the server used, so an older preview is not read as the current policy), "不适用" for null rules, protection rows as outside automatic cleanup, and says it is a hypothetical projection that deletes nothing.

##### 4. Validation & Error Matrix

| Input/state | Result |
|---|---|
| Host mount, collapsed card, project switch | No quick-history request |
| Status malformed / 404 / 409 / 500 / transport | "自动快照状态读取失败：…", old status kept, no retry |
| Status, policy or preview 401/403 | Reset, error toast, `access-lost`; host clears selection and project list |
| Invalid policy draft | Save disabled, inline errors, no request |
| Save while a status read is in flight | Refused (UI and code), no PUT |
| Refresh/paging while saving | Disabled; an older in-flight status read is discarded after a matching 200 |
| Policy non-auth 4xx | "策略未保存：…", input kept, no GET |
| Policy 5xx / no status / malformed or mismatched 200 | Unknown-outcome warning, summary marked, earlier policy reads invalidated, one fresh GET policy, summary unchanged, no second PUT |
| Unknown-outcome re-read fails | "未能读取服务器当前策略：…"; manual re-read only |
| Re-save in the unknown-outcome editor | Allowed; confirmed when it tightens against the post-settlement reading or the (possibly refreshed) summary, and always without a reading ("未能确认服务器当前策略"); a confirmed 200 clears the mark; a definite 4xx keeps the mark and the "此前的保存结果未确认" wording |
| Save while a manual 重新读取服务器策略 is in flight | Refused (UI and code); allowed again once it settles |
| 取消编辑 after an unknown outcome | Reading discarded, mark kept; 编辑策略 refused (UI and code) until a successful 刷新状态 |
| PUT settles after collapse, deactivation, auth/storage/session change | Nothing published; one neutral "未确认是否已保存" warning naming 展开 / 「刷新状态」 while mounted; none after unmount |
| Same, while the card has been re-expanded | Summary marked "此摘要可能早于该保存"; edit and save refused (UI and code) until a status read issued after the settlement succeeds; an earlier in-flight read does not clear the mark |
| Definite 4xx refusal settling after such a reset | "…服务器拒绝了该请求，策略未保存：…" while mounted, no mark; none after unmount |
| Tightening confirmation accepted after collapse, deactivation, auth/storage/session change | No PUT; "确认期间本页已重置，保存请求未发送，策略未保存" while mounted; none after unmount |
| Preview 404 | Old preview cleared; "项目不存在或已进入回收站…" |
| Preview 409 `BASELINE_BUSY` | Neutral busy text, old preview kept |
| Preview other error, malformed (incl. policy) or foreign project | Error text, old timestamped preview kept |
| Collapse, deactivation, `crf:auth-expired`, cross-tab `crf_token` storage, silent session change, unmount, project A→B→A before a read settles | Late read success/error discarded without message; card collapsed / preview cleared |

Known inherited limit: the server refreshes the token on every authenticated response (`dependencies.py:32-33`) and `useApi` treats any token change as a new session, so a request in another tab of the same origin resets this card (and the S4a-1 host) and drops half-typed policy input. Identity-based session comparison is a §3 change outside this slice; the neutral warning above keeps a dropped save outcome from passing silently. An `ElMessageBox.confirm` left open after a reset is not closed (no global `ElMessageBox.close()`, as in `useDesignBaselines.remove()`); confirming it sends nothing and says so. A 401/403 that settles after a reset is only reported as not saved; like every late result it does not trigger `access-lost`, so the host keeps its project list until its next request fails (pre-existing pattern shared with the S4a-1 host). After an unknown outcome the page never compares the unconfirmed body with later readings, so a write that commits after the post-save read stays unnoticed until the next 刷新状态 or re-read. While the summary is marked it still counts as a tightening baseline, so a re-save can ask for one unnecessary confirmation (safe side; backlog: compare the summary only when unmarked). A definite refusal of a re-save shows "策略未保存：…" beside the earlier "此前的保存结果未确认…可能已保存" note; the "此前的" prefix separates the two outcomes.

##### 5. Good / Base / Bad Cases

Good: the card shows "not running" and an old recorded round with its caveat; loosening saves exactly the sent body; tightening asks first; a 502 shows a fresh server policy separately with no second PUT. Base: no round yet reads "尚无轮次记录", null capture fields read "无记录", disabled rules preview as exclusion `disabled` with "不适用". Bad: fetch on mount or project switch, retry a PUT after 5xx, update the summary from an unconfirmed outcome, let a pre-save status read restore the old policy, reuse a pre-save policy reading as verification, treat a summary read issued before a post-reset settlement as verified, judge a re-save after an unknown outcome against only one of the readings the page holds, reveal stale rows on re-expand, show unknown codes as success, or claim the page restores.

##### 6. Tests Required

- `quickHistoryLabels.test.js` (node): closed frozen label sets; null/unknown/prototype-key fallbacks; design-or-state change wording; exact/decimal formatting at 0, 1, 999,999, 10^6, 1,234,567, 5·10^8, 2^53−1 and invalid values; strict integers; complete bodies and "存储上限" errors; response/same/tightening/describe helpers; source guard (no `v-html`, `fetch(`, browser storage or POST/PATCH/DELETE).
- `QuickHistoryControls.spec.js`: collapsed no-GET; one-GET expand and rendering; nullable/unrecorded/unknown codes; paging offset; malformed status; late results after collapse and each departure, where re-expanding while a new read is pending must not show stale rows (otherwise a scope-less publication guard survives); 401/403; 404/409/500/null retention; loosen, tighten ("可能删除更多"), cancel, late confirmation, validation, 422, unknown outcomes (coded 500, 502, TypeError, mismatched 200), failed re-read, a synchronous double `element.click()` that reaches the code guard before the button re-renders, the unconfirmed-save warning per departure (none after unmount) naming 「刷新状态」, a confirmation accepted after leaving warning "保存请求未发送" (none after unmount), collapse+re-expand still blocked until the first PUT settles (handler invoked directly past the disabled button), a settlement on a re-expanded card marking the summary and refusing edit/save past the disabled buttons until a later refresh (a read issued before the settlement does not clear it; the refreshed policy drives the tightening confirmation), save refused during a pending status read, refresh/paging disabled during a save with an older page read discarded after the 200, manual re-read disabled while saving, a second unknown outcome forcing a fresh post-PUT read, unknown-outcome re-saves confirmed against the post-settlement reading and against a summary refreshed after it ("新策略比页面上已读取到的策略更严格"), always confirmed without a reading, save refused during a manual re-read (past the disabled button), a manual re-read started during the second save (past the disabled button) discarded after that save's unknown outcome, a definite refusal in the unknown editor keeping the "此前的保存结果未确认" mark, the unknown-outcome mark (kept after 取消编辑 until 刷新状态, cleared by a later refresh or a confirmed re-save), a post-reset 4xx reported as not saved without a mark (none after unmount), 401/403 on save; host copy, no quick-history GET on mount, and `access-lost` clearing selection and project options.
- `QuickCleanupPreview.spec.js`: click-only GET, all fields including the policy line, exclusions, latest-unusable suspension, busy, 404 from empty and over an existing preview, malformed policy rejected, retention on 500/null, 401/403, project mismatch, switch without GET, late results across A→B→A/deactivation/auth/silent session/unmount.
- `AppDesignBaselines.spec.js`: no quick-history GET on admin mount; ordinary users never GET/PUT `/api/admin/quick-history`.
- Comparable component coverage must not decrease; mounts are not live-browser evidence.

##### 7. Wrong vs Correct

Wrong: re-send the PUT after a 502, or assign `status.value.policy = result` without comparing it to the sent body. Correct: treat 5xx/transport/mismatch as unknown, GET the policy once after the PUT settled, show it apart from form and summary, and let the administrator decide. Wrong: guard late status by ticket only; a collapsed card hides it and re-expanding reveals stale rows. Correct: require the uninterrupted lifetime/session/active/expanded scope and the newest ticket before validation and publication. Wrong: publish a saved policy while an older status read is in flight, so it later reverts the summary and the next edit skips the tightening check. Correct: keep saves and status reads mutually exclusive and invalidate in-flight status reads before publishing the confirmed policy. Wrong: when a save settles after a reset, trust the summary a re-expanded card shows, or clear the mark when any read lands. Correct: mark the summary, refuse edit/save, and clear the mark only on a successful status read issued after the settlement. Wrong: after a 502 compare the next save with only one reading (the pre-save `status.policy`, or only `serverPolicy` after 刷新状态 brought a newer summary). Correct: confirm when the body tightens against any policy the page has read since, or when there is no reading, and refuse saves while a re-read is in flight.

#### C6 S4b-1 Explicit Quick Deletion

##### 1. Scope / Trigger

Quick rows of both origins in the archive host gain "删除记录", a frontend-only caller of the S1b quick DELETE (no backend, API or schema change). It is an irreversible administrator write, so the confirmation, scope and outcome rules below are binding.

##### 2. Signatures

`useDesignBaselines(active).removeQuick(row)`, exported beside `remove`. `DesignBaselinesView.vue` renders `<el-button v-else link type="danger" :disabled="deleting" :aria-label="`删除记录 #${row.capture_seq}`" @click="removeQuick(row)">删除记录</el-button>` after the formal-only buttons. Request: `api.del('/api/admin/projects/{project}/quick-history/{row.id}', { data: { confirm_history_loss: true }, withResponse: true })`. Refusals are classified by `isDefiniteRefusal`, exported from `useQuickHistoryControls.js` (integer 4xx).

##### 3. Contracts

- Single flight within one page scope: `deleting` is shared with the formal pair delete and set before the confirmation, so every delete button stays disabled until the outcome and its follow-up list read finish, and a second click returns at the code guard. A project switch, deactivation, an auth event (`crf:auth-expired`, a `crf_token` storage change) or a 401/403 `report()` resets the flag, so the buttons re-enable while an old DELETE may still be pending. That old request's late outcome never clears a newer operation's flag, and the server's in-process per-project removal lease (`project_history_removal`) answers 409 `BASELINE_BUSY` to a DELETE that overlaps another removal or a read of the same project.
- Captured at click time: URL, the owner phrase (项目「name」的快速记录, or `项目 #id 的快速记录` when the selected project is not in the loaded project list, e.g. after paging that list or a refresh without it), record name `#capture_seq` and the current list page.
- `ElMessageBox.confirm` (title 删除快速记录, buttons 删除记录 / 保留记录, type warning) names the project, label and `#capture_seq` and says: the design data is deleted permanently and can no longer be viewed, compared or restored; a restore-protection snapshot keeps its restore receipt; capture sequence numbers are never reused; a record used by an active restore review cannot be deleted.
- After the confirmation the uninterrupted scope (lifetime, project, session generation, `active`, not disposed) is rechecked; a departure sends nothing and, while mounted, warns "确认期间本页已切换或重置，项目「…」的快速记录 #N 的删除请求未发送".
- One DELETE per confirmation, never repeated. A matched 200 refreshes page 1; every other current-scope outcome refreshes the page the row was on (captured at click time, even if the admin paged away meanwhile), once. If that page no longer exists because the list shrank, the pager, kept mounted while `page > 1` (`v-if="total > 20 || page > 1"`), moves to the last existing page through Element Plus's own correction (`current-change`), which is one more read and never an empty page without a pager; the same condition covers 刷新记录. 401/403 clear project, rows and project list like every archive 401/403 and skip the refresh.
- A 200 is success only when `deleted === true` and `id`, `capture_seq` and `origin` equal the row: close that row's open detail, clear the error banner and toast "快速记录 #N 已删除". Any other 200 body (null included) also closes the row's detail but reports an unknown outcome.
- Wording: a 4xx is a definite refusal, "快速记录 #N 未执行删除：<server text>"; it never claims the record still exists (a 404 means it is gone). A 5xx, transport loss, an unreadable response or a mismatched 200 is unknown: "快速记录 #N 的删除结果未确认，页面不会自动重试，请在重新读取的列表中核对：<text>".
- A DELETE that settles after the scope ended publishes and refreshes nothing; while mounted it warns once, naming the project: a matched 200 "项目「…」的快速记录 #N 已删除；结果返回前本页已切换或重置，列表未刷新", a 4xx "项目「…」的快速记录 #N 未执行删除（结果返回前本页已切换或重置）：<text>", otherwise "项目「…」的快速记录 #N 的删除结果未确认；结果返回前本页已切换或重置，请回到该项目重新读取记录核对". After unmount it is silent.
- The F-1 alert reads "本页可查看快速记录，也可逐条永久删除；暂不提供恢复" (the restore wording changes at S4c-2b).

##### 4. Validation & Error Matrix

| Case | Behavior |
|---|---|
| Cancel / close | No DELETE, refresh or message; buttons re-enabled |
| Confirmed after project switch, A→B→A, KeepAlive departure, `crf:auth-expired`, cross-tab `crf_token` storage, silent session change | No DELETE; one "删除请求未发送" warning (silent after unmount) |
| 200, matching identity | Row's detail closed; banner cleared; success toast; page 1 refreshed once |
| 200, mismatched or null | Row's detail closed; unknown text; the row's page refreshed once |
| 409 `BASELINE_BUSY` (review pin or removal lease), 404 `QUICK_SNAPSHOT_NOT_FOUND`, other 4xx | "快速记录 #N 未执行删除：…"; the row's page refreshed once |
| 403, or a 401 that did not end the session | "快速记录 #N 未执行删除：…"; project, rows and project list cleared; no refresh |
| A real 401 (`useApi` fires `crf:auth-expired` before throwing) | Scope already reset: no error text or refresh; App unmounts the page, so it stays silent (one late warning only if still mounted) |
| 500 `QUICK_SNAPSHOT_DELETE_FAILED` / `BASELINE_INTEGRITY_FAILED`, other 5xx, transport loss | Unknown text; the row's page refreshed once; never re-sent |
| Settles after a departure | One late warning by outcome, naming the project; no refresh; silent after unmount |
| Leave and return while a DELETE is pending | Buttons re-enabled; a new delete runs its own single DELETE; the old outcome only warns |
| Paged away while a DELETE is pending | The click-time page is refreshed |
| The refreshed page no longer exists (list shrank) | The pager stays and moves to the last existing page: one more read |

Known limits: a 403 that settles after a departure only warns; it skips `report()`'s clearing of the project and project list (as in S4a-2). A session-generation change without an auth event makes the outcome late but does not reset the flag, so the delete buttons stay disabled until the next reset (the safe direction; the app shell always pairs a session change with an unmount or an event, and the formal delete behaves the same). A matched success clears any error banner, formal ones included; a pending formal capture keeps its own request card (as after `openCapture`). With two admin tabs, a request in the other tab renews the token and its `crf_token` storage event resets this page, so a pending DELETE's outcome arrives only as a late warning (the S4a-2 limit). A detail read started while the DELETE is in flight can still open afterwards, showing the record's immutable content or a 404 error. A deletion does not refresh an already loaded cleanup preview or global status card; both are point-in-time reads with their own refresh buttons. The confirmation keeps Element Plus's default focus on the confirm button (Enter confirms), as the formal delete does; safe default focus is planned with the S4c-2b restore confirmation. Other row buttons (查看设计, 删除整对, downloads) keep generic accessible names.

##### 5. Good / Base / Bad Cases

Good: confirm, a 200 with the row's identity, the detail closed, one refresh without the row. Base: a 409 while a restore review pins the row says the deletion was not executed and refreshes that page. Bad: re-send after a 5xx, report success from a mismatched 200, send a DELETE confirmed after a project switch, re-enable delete buttons within the same scope before the outcome settles, let an old request's late outcome end a newer one, or leave the admin on an empty page without a pager.

##### 6. Tests Required

`QuickHistoryDeletion.spec.js`: both origins offer the button with per-record accessible names; cancel sends nothing and the confirmation names the project and covers the four facts; a selected project missing from the loaded list is named `项目 #id 的快速记录`; exact URL and body; only the deleted row's detail closes, and a mismatched 200 closes it too; five mismatched 200s; 409/404/500/502/transport each give one DELETE and one refresh with record-named text; 401/403 without a session end clear state; a real 401 that fires `crf:auth-expired`; page-2 refresh by outcome, a mismatched 200 included; a page change while the DELETE is pending still refreshes the click-time page; a page-2 refusal after the list shrank to 20 lands on page 1 through the pager; a refusal banner cleared by a later success; five departures, KeepAlive and unmount during the confirmation; four late outcomes naming the project and unmount after the DELETE; leave-and-return with a second delete whose flag survives the first's late outcome; double click; disabling shared with the formal delete. Host edits: quick-row buttons, the absent-entry regex (`恢复|预览恢复|清理快速|保存策略`) and a page-2 刷新记录 after the list shrank (back to page 1, pager gone) in `DesignBaselinesView.spec.js`; the F-1 copy in `QuickHistoryControls.spec.js`.

##### 7. Wrong vs Correct

Wrong: report every failure as "not deleted" and stop. Correct: separate 4xx refusals ("未执行删除") from unknown outcomes, refresh once and never re-send. Wrong: trust any 200. Correct: compare `deleted`, `id`, `capture_seq` and `origin` with the row before saying it was deleted. Wrong: a late warning that only says "#12" while another project is shown. Correct: name the project captured at click time.

#### C6 S4b-2 Mixed Comparison

##### 1. Scope / Trigger

The archive host's comparison admits quick records of both origins beside formal archives. Frontend-only: the S1b composed endpoint already compares any two same-project records with the §19 `ComparisonQuery` / `ComparisonResult` contract; the formal endpoints and the Word report are unchanged.

##### 2. Signatures

- `historyRecordName(record)`, exported from `useDesignBaselineComparison.js`: `${label}` plus ` #${capture_seq}` for `data_only` (quick labels are constants). `historyRecordOptionLabel(record)` is `${historyRecordName(record)} · ${historyCapabilityLabel(record)} · ${created_at}`, used for both selects.
- `useDesignBaselineComparison(...)` also returns `reportAvailable` (both displayed sides `formal_pair`) and `resultNames` (`{ before, after }` from `historyRecordName` of the selected rows while a result is shown, else null).
- Request: two `formal_pair` sides keep `GET /api/admin/projects/{id}/design-baselines/comparison?before_id&after_id[&form_id][&category]`; any `data_only` side sends the same query to `/design-history/comparison`. The report stays `/design-baselines/comparison/report`, requested only when `reportAvailable`.
- View hooks: `data-test="comparison-quick-side"` notes; `data-test="comparison-report-unavailable"` with `id="baseline-comparison-report-reason"`, which the disabled report button names in `aria-describedby`.

##### 3. Contracts

- `recordOptions` admits `formal_pair` and `data_only` rows (other kinds stay out); selected metadata still survives history paging.
- The request scope captures both selected kinds. Besides the §19 id/project/filter/hash checks, a result is published only when `before.kind` and `after.kind` equal them; otherwise "比较失败：比较结果与当前选择不一致，请重新比较" and nothing is shown.
- A result with a quick side keeps the report button visible but disabled, shows "含快速记录的比较不提供 Word 修订摘要：修订摘要只为两条正式留档生成。" (linked to the button by `aria-describedby`), hides the formal report note, and `downloadReport()` returns before any request. A formal pair renders neither the reason nor `aria-describedby`.
- The result heading, quick notes and details headings name each side with `resultNames`, e.g. "正式留档 → 自动快照 #12". `HistoryRecordInfo` carries no `capture_seq`; every selection change clears the result synchronously, so while a result is shown the selected rows are the compared records.
- Each quick side gets a visible note above the counts, not only inside the collapsed details: "<比较起点|比较终点>是快速记录「name」，创建于 created_at（UTC）。该记录只含设计数据，没有 Word 原件，也未保存 Logo、附件或独立列宽，这些区域不参与比较。" The backend warning (至少一侧为数据快照…) still appears in the warnings list (C6-AC5).
- Copy: "可选择当前项目的正式留档或快速记录；已选标签可跨历史页保留。含快速记录的比较只覆盖设计数据，不提供 Word 修订摘要。…"; placeholders 选择比较起点记录 / 选择比较终点记录; run button 比较所选记录; "改选记录或筛选后，请显式重新比较…"; details summary "记录来源、能力与校验值…". The formal report note keeps 留档 because it only appears for formal pairs.
- Direction, filters, resets, generations, `reportFailure` (401/403/404) and download publication are unchanged from §19.
- Known limits (accepted LOW, backlogged):
  - Deleting a selected record from history page 2 or later reloads page 1. The comparison's row watcher ignores page changes, so the deleted record stays selected (and any result stays shown) until a rerun gets 404 and resets with the server message. Same-page deletion clears it. This predates S4b-2 for formal records; S4b-2 makes it reachable for quick records, which S4b-1 lets the admin delete. There is no data risk. Possible fix: the host signals the deleted id or advances the comparison context.
  - A selected quick record removed by automatic cleanup: comparing gets 404 and both selections reset with "历史记录不存在或不属于此项目" (§19). The host list is not refreshed, so the stale row can be picked again until the list reloads. This goes with the analogous refresh planned for S4c-2a.
  - The backend warning says 数据快照 while the UI says 快速记录. S5 explains both terms in the README; a UI gloss is a post-C6 wording follow-up (C6 S5 board), and the backend text is out of scope.

##### 4. Validation & Error Matrix

| Case | Behavior |
|---|---|
| Formal + formal | Formal endpoint; report enabled without `aria-describedby`; no quick note |
| Formal + quick, quick + formal, quick + quick (either origin) | Composed endpoint; report disabled with the linked reason; one note per quick side |
| Two quick records with the same label | Heading, notes and details headings differ by `#capture_seq` |
| Returned kind differs from the selection (either side) | "比较失败：比较结果与当前选择不一致，请重新比较"; no result |
| Direct `downloadReport()` with a quick side | No request |
| Form or category filter on a mixed pair | Same `form_id` / `category` query on the composed endpoint |
| 401 / 403 / 404 / other failures | As §19 (404 limits above) |

##### 5. Good / Base / Bad Cases

Good: compare a restore-protection snapshot with the formal archive before it and read which areas are not compared. Base: two formal archives behave as before, report included. Bad: send a quick id to the formal endpoint or report, publish a result whose kinds differ from the selection, disclose the quick limits only inside the collapsed details, offer a Word report for a quick side, or name two same-label snapshots identically.

##### 6. Tests Required

`DesignBaselineMixedComparison.spec.js`. Its mock server fails any request whose route does not match the kinds: formal pair → formal endpoint, any quick side → composed.

- Options and selection:
  - option labels with sequence and kind in both selects, two `自动快照` options told apart by `#capture_seq`;
  - unknown kinds are neither offered nor comparable.
- Routing and names:
  - formal + quick: exact composed URL, heading "正式留档 → 自动快照 #12";
  - quick + quick (protection): composed URL, two notes;
  - two same-label snapshots: heading, notes and details headings by sequence;
  - formal + formal: formal endpoint, enabled report without `aria-describedby` or reason, formal note, no quick notes.
- Report and notes:
  - report disabled in three directions (quick → formal, formal → quick, protection → quick) with the composed URL, the reason, `aria-describedby` equal to the reason's id, and no formal note;
  - one note per quick side (start, end) with the UTC wording;
  - the 记录 copy (run button, hint, details summary).
- Other:
  - filters on the composed endpoint;
  - a kind mismatch on either side is rejected;
  - direct `downloadReport()` sends nothing.

Edits to existing specs:
- `DesignBaselineComparison.spec.js`: the copy, the inverted quick-option test, and the capability-display test, which now selects a realistic scheduled quick row;
- `DesignBaselinesView.spec.js`: choices include quick ids.

##### 7. Wrong vs Correct

Wrong: keep one endpoint and let the formal reader 404 quick ids. Correct: route by the selected kinds and verify the returned kinds. Wrong: silently drop the report button. Correct: keep it visible and disabled, with the reason in text linked by `aria-describedby`. Wrong: name a quick side by its constant label. Correct: append `#capture_seq` from the selected row, because the result carries none.

#### C6 S4c-1 Receipts and Protection Link

##### 1. Scope / Trigger

The archive host gains a per-project, read-only restore-receipt list, and a restore-protection snapshot's detail shows the receipt of the restore that saved it. Frontend-only consumer of the accepted S3b-3 receipt list and the S1b quick detail's `restore_receipt`; no backend, API or schema change. No restore, review, outcome lookup or repair entry (S4c-2a/b); the F-1 "暂不提供恢复" copy stays until S4c-2b.

##### 2. Signatures

- `quickHistoryLabels.js` (pure):
  - `isRestoreReceiptItem(value)` accepts only the closed `RestoreReceiptItem`. `request_id`, `target.id` and `protection.id` are 32-character lowercase hex strings. `target.origin` is `scheduled` or `restore_protection`, and `target.content_hash` is a 64-character lowercase hex string. `protection.retained` is a boolean. `committed_at`, `actor_username` and `resulting_revision` are strings, and `retired_proposals` is a safe integer ≥ 0.
  - `shortDigest(hash)` returns the first 12 characters.
  - `shortRevision(tag)` maps `"crf-design-v1:p{n}:{hex32}:r{k}"` (quotes included) to `r{k} · {first 8 hex}…` and returns any other value unchanged.
- `useQuickHistoryControls.js` also exports `isAccessLoss`, `failureText` and `listenForAuthChange`, with unchanged bodies, for reuse.
- `useQuickRestoreReceipts({ projectId, active }, onAccessLost)` returns `{ items, total, page, loaded, nextBefore, loading, error, refresh, older, newer }`, with `RESTORE_RECEIPT_PAGE_SIZE = 20`.
- `QuickRestoreReceipts.vue`:
  - props: `projectId` (required Number), `active`, and `rows` (the host's current history page);
  - emits: `access-lost` and `show-record(row)`;
  - hooks: `data-test="restore-receipt"` on each item and `data-test="restore-receipts-summary"`; the link buttons carry `aria-label` "查看目标记录 #{capture_seq}" or "查看保护快照 #{capture_seq}";
  - items are keyed by position: `request_id` is unique only per project, administrator and request (`uq_design_restore_request_identity`), so two administrators' receipts can share one, and each page is replaced whole.
- Host `DesignBaselinesView.vue`:
  - mounts `<QuickRestoreReceipts v-if="projectId" :key="projectId" :active :project-id :rows @show-record="showDetail" @access-lost="loseArchiveAccess">` after the cleanup preview;
  - inside the `data_only` detail, `<p v-if="detail.origin === 'restore_protection'" data-test="detail-restore-receipt">` renders the computed `detailReceipt`.
- Request: `GET /api/admin/projects/{id}/quick-history/restores?limit=20[&before={cursor}]`, through `api.get` only.

##### 3. Contracts

- **Click only.** Mounting, selecting a project and refreshing history send no receipt request. The button reads 读取恢复回执 until a read has succeeded, then 刷新恢复回执; both read page 1. There is no automatic retry or polling. S4c-2b amends this clause: after this page's own restore outcome (completed or unconfirmed), the host calls the exposed `reload()`, which starts a new lifetime and reads page 1 only while `active` ("C6 S4c-2b").
- **Keyset paging.**
  - 较早的回执 sends the server's `next_before` as `before`. It is disabled when `next_before` is null.
  - 较新的回执 re-reads the previous page from the cursor stack this page followed (`[null, c2, c3, …]`). It is disabled on page 1.
  - The pager appears only when `page > 1 || next_before !== null`.
  - The summary reads "共 {total} 条回执 · 第 {page} 页"; an empty page reads "无恢复回执记录".
- **Publication.**
  - A result is published only within the lifetime its request started in. These all increment the lifetime: a project or `active` change (`flush: 'sync'`), `crf:auth-expired`, a cross-tab `crf_token` storage event, a session-generation change seen before or after the read, and unmount.
  - The list shape is then checked: `items` is an array of valid items, `total` is a safe integer ≥ 0, and `next_before` is null or a positive safe integer.
  - `loading` admits one read per lifetime. A read from an earlier lifetime may still be pending, but it can no longer publish.
  - A late success or failure publishes nothing: no list, error, toast or `access-lost`.
- **Item text.** Each item shows:
  - 提交时间（UTC）;
  - 执行管理员;
  - 恢复目标 `{origin}快照 · 设计校验值 {first 12}`;
  - 恢复前保护快照 已保留 or 已删除（回执仍保留）;
  - 失效的 Agent 共享定义变更提案 N 条. The apply rejects every pending or approved, still unapplied shared-definition proposal of the project, unexpired ones included (§16 "C6 restore apply"), so the label says neither 撤销 (the editor's undo) nor 过期;
  - 恢复后版本, as `shortRevision` inside `<code title="{full tag}">`;
  - 请求编号, the full id.

  All text goes through interpolation (no `v-html`).
- **List links.**
  - 查看目标记录 and 查看保护快照 appear only when that id is a row on the host's current history page. 查看保护快照 also requires `retained`.
  - A link emits the row; the host opens it with `showDetail(row)`, using its usual detail GET and checks.
  - Otherwise a target reads "（不在当前历史页；可能在其他页，也可能已被删除）": the item carries no existence flag, and a target may have been deleted explicitly or by cleanup. A retained protection reads "（不在当前历史页）". The component never reads other pages to find a record.
- **Detail link.** A restore-protection detail shows its receipt as one sentence:

  "这条恢复前保护快照由 {actor} 于 {committed_at}（UTC）执行的恢复保存；恢复目标为{origin}快照（设计校验值 {12}），该次恢复使项目中全部待审批或已批准、尚未应用的 Agent 共享定义变更提案失效（共 N 条，含未过期的），恢复后版本 {short}，请求编号 {id}。"

  When N is 0, the middle clause reads "该次恢复时项目中没有待审批或已批准、尚未应用的 Agent 共享定义变更提案，没有提案失效，" instead. This is exact: apply rejects precisely the set it rereads, and that set must equal the reviewed one (`design_restore_apply_service.py` `_check_binding`, `_retire_proposals`), so 0 means there were no such proposals at the restore.

  `null` reads "恢复回执：无记录". Anything that fails `isRestoreReceiptItem`, including an absent field, reads "恢复回执格式不正确，未显示". A valid receipt whose `protection.id` differs from the detail's `id` reads "恢复回执与这条快照不对应，未显示", in line with the identity checks of `showDetail`. Scheduled details render no receipt line.
- **Copy.** The section note says four things: the server saves one receipt with each restore commit, whether or not this page is open; the list runs newest first; a receipt holds only the commit time, the administrator, ids, hashes and counts, never design content; the retired proposals are all of the project's pending or approved, still unapplied Agent shared-definition proposals at restore time, unexpired ones included, and Agent access shows them as 已拒绝. Nothing here offers restore, and a missing receipt is never presented as proof that a restore did not happen (outcome lookup is S4c-2b).
- **Messages.** Failures appear inline as a warning `el-alert`. Only access loss also shows a toast, because it clears the section.

##### 4. Validation & Error Matrix

| Case | Behavior |
|---|---|
| Mount, project selection, history refresh | No receipts GET |
| 200 valid | Items, summary and pager published; the button reads 刷新恢复回执 |
| 200 malformed (items not an array, an invalid item, negative total, `next_before` ≤ 0 or not an integer) | "恢复回执读取失败，列表未更新：恢复回执与预期格式不符"; previous page kept |
| 409 `BASELINE_BUSY` | "项目历史正忙（可能正在恢复或删除记录），回执列表未更新，请稍后手动刷新"; previous page kept; no retry |
| 404 | List cleared; "项目不存在或已进入回收站，无法读取恢复回执"; the button reads 读取恢复回执 again |
| Other failure or transport loss | "恢复回执读取失败，列表未更新：{message}"; previous page kept |
| 401 / 403 | Section reset; toast "恢复回执读取被拒绝：…"; `access-lost` makes the host's `loseArchiveAccess()` clear the project and the project list |
| Second click while reading | Ignored by the disabled button and the code guard; one GET |
| Project A→B→A, deactivation, `crf:auth-expired`, `crf_token` storage event, silent session change or unmount while reading | Late success or failure discarded silently |
| Project switch | Section remounts (host key) or resets; no automatic read |
| Protection deleted (`retained: false`) | "已删除（回执仍保留）"; no 查看保护快照 |
| Target not on the current history page | "（不在当前历史页；可能在其他页，也可能已被删除）"; no button |
| Retained protection not on the current history page | "（不在当前历史页）"; no button |
| 较早的回执 fails with busy, another failure, transport loss or a malformed list | Error shown; page number, items and cursor stack unchanged; the next 较早的回执 sends the same `before`. A 404 or 401/403 follows its own row above |
| Two receipts with the same `request_id` (different administrators) | Both shown in server order; no key collision across a refresh |
| Silent session change, then a click | The old list is cleared, then the read runs in the current session and publishes |
| Detail receipt naming another protection id | "恢复回执与这条快照不对应，未显示" |
| Unparsable `resulting_revision` | Shown unchanged; the full value is also in `title` |

Known limits:
- Links resolve only against the host's current history page. Records on another page need manual paging; there is no cross-page lookup, by design.
- The list is a point-in-time read. A later restore, protection deletion or cleanup does not refresh it. S4c-2b adds a refresh after its own restore outcome.
- S4c-2b handoff: the host cannot trigger a refresh yet. S4c-2b's refresh after an apply or `RESTORE_REQUEST_CONFLICT` must start a new lifetime before reading; otherwise a manual read already in flight would drop the refresh, and its older result could still publish. The refresh must respect `active`, and S4c-2b amends the click-only clause. Resolved in S4c-2b: `reload()` resets first, reads nothing while inactive, and runs after a completed or unconfirmed outcome (`RESTORE_REQUEST_CONFLICT` is unconfirmed there).
- The S4a-2 session limit applies: a request in another tab of the same origin renews the token, and that resets this section.

##### 5. Good / Base / Bad Cases

Good: after another administrator restored the project, 读取恢复回执 lists the receipt with its protection snapshot retained; 查看保护快照 opens that detail, which names the same request. Base: a project without restores reads "无恢复回执记录"; a protection snapshot deleted later keeps its receipt, marked 已删除. Bad: read receipts on mount, follow `next_before` from a stale page, publish a late result after a project switch, render part of a malformed receipt, look up rows on other history pages, or treat a missing receipt as proof that a restore did not happen.

##### 6. Tests Required

- `quickHistoryLabels.test.js` (node):
  - `isRestoreReceiptItem` accepts scheduled and protection targets and rejects 15 invalid variants, including an array-wrapped id, an uppercase target id and a short protection id;
  - `shortDigest`;
  - `shortRevision` for a valid tag and an opaque one;
  - a source guard over `useQuickRestoreReceipts.js` and `QuickRestoreReceipts.vue`: no `v-html`, `fetch(`, browser storage, token code or POST/PUT/PATCH/DELETE, and `api.get` is used.
- `QuickRestoreReceipts.spec.js` (31 tests):
  - click-only first-page URL and button rename; the note, including the retired-proposal sentence;
  - full item text, `code[title]` and summary; an unparsable revision shown unchanged;
  - empty page without pager; deleted protection; both links emit their rows and carry per-record `aria-label`s; the not-on-page texts (the target's names possible deletion);
  - three-page keyset paging there and back, with exact URLs and disabled ends; a failed 较早的回执 keeps page, items and cursor stack;
  - two receipts sharing a `request_id` across a refresh (no duplicate-key warning);
  - double click sends one GET;
  - busy and 500 keep the old page; 404 clears; 401/403 emit `access-lost` and toast; five malformed first reads, which show no summary or "无恢复回执记录";
  - six departures with a late success; a silent session change before a click, whose read is held open to prove the old list is gone before the new one arrives;
  - late 403 and 500 after deactivation (no `access-lost`, toast or alert);
  - project switch without a read.
- `QuickRestoreReceiptLink.spec.js` (12 tests, host):
  - protection detail sentence, and its zero-count wording; `null` reads 无记录; scheduled shows none; malformed reads 格式不正确; another protection id reads 不对应;
  - closing the protection detail removes the receipt line without errors;
  - the section appears only after a project is selected, and no receipts GET happens before the click;
  - 查看保护快照 and 查看目标记录 open the detail through the host's detail GET;
  - KeepAlive leave and return clears the list without a new read (this pins the host's `:active` wiring);
  - a receipts 403 clears the selection.
- `DesignBaselinesView.spec.js`: the anchored absent-entry regex `^(恢复|预览恢复|清理快速|保存策略)` still holds with the section mounted (S4c-2a narrows it to `^(恢复|确认恢复|清理快速|保存策略)` once 预览恢复 exists). The receipt buttons start with 读取, 刷新, 查看 or 较.
- Comparable component coverage must not decrease. Component mounts are not live-browser evidence.

##### 7. Wrong vs Correct

Wrong: guard late receipts with a request ticket alone. After A→B→A, the first A read is still the newest ticket, so a page the user saw cleared would reappear. Correct: tie publication to the lifetime, which every departure increments synchronously.

Wrong: derive the newer page from `next_before` arithmetic, or re-read page 1 and walk forward. Correct: keep the cursor stack this page actually followed.

Wrong: show the parts of a receipt that look valid, such as the actor and time beside a malformed hash. Correct: reject the whole list, keep the previous page and say the list was not updated.

Wrong: label the count 撤销的过期提案. Correct: the apply rejects every pending or approved, still unapplied proposal, unexpired ones included; say 失效 and say they are included.

Wrong: key items by `request_id`. Correct: it is unique only per administrator; key by position, because each page is replaced whole.

#### C6 S4c-2a Restore Preview and Expired-Proposal Retirement Step

##### 1. Scope / Trigger

Each quick-history row on the archive host gains 预览恢复. A dialog keyed per project requests the S3a restore preview for that record and shows the plan, the current → planned differences, the proposal effect and the exclusions. When the preview is refused because more than 5000 proposals would be retired, the dialog offers the S3b-1 expired-proposal retirement, one confirmed POST per click. This is a frontend-only consumer of the accepted S3a and S3b-1 routes; no backend, API or schema change. No restore execution, review-token retention, outcome lookup or receipt refresh (all S4c-2b); the F-1 "暂不提供恢复" copy stays until S4c-2b.

##### 2. Signatures

- `quickHistoryLabels.js` (pure):
  - `RESTORE_TABLE_LABELS` (frozen, server table order: unit, codelist, codelist_option, field_definition, form, form_field, field, visit, visit_form) and `RESTORE_TABLES`; `RESTORE_COUNT_COLUMNS` = survivors 保留（编号不变）, targets 按快照新建, obsolete 删除, rebound 改号重建; `RESTORE_EXCLUSION_LABELS` (the five S3a exclusion codes); `RESTORE_ADVISORY_LABELS` (`duplicate_project_name`); `DIFFERENCE_COUNT_KEYS` (`total` and the nine count keys).
  - `isRestorePreview(value, { projectId, targetId })` accepts only the closed `RestorePreviewResponse` for that project and record (§3).
  - `restoreRetirementText(count)`, `describePreviewRefusal(failure) → { kind, message }`, `isRetirementResult(value)`, `proposalCountText(count)`, `describeRetirement(result) → { next: 'repreview' | 'again' | 'blocked', lines }`, `retirementFailureText(failure)`.
- `useDesignBaselineComparison.js`: `COMPARISON_COUNT_LABELS` and `comparisonCountText(counts)`, shared by the archive comparison and the preview.
- `DesignComparisonGroups.vue`: props `groups` (required Array), `anchorPrefix` (required String), `open` (Boolean, default false). The archive comparison renders it open with prefix `comparison-change`; the preview renders it collapsed with `restore-preview-{useId()}-change`, so both can be on the page without anchor collisions.
- `useQuickRestoreReview({ projectId, active }, { onAccessLost, onTargetMissing })` returns `{ visible, target, result, groups, refusal, loading, retiring, retirement, retirementError, canRepreview, canRetire, preview, repreview, retire, close }`.
- `QuickRestoreReviewDialog.vue`: props `projectId` (required Number) and `active` (default true); emits `access-lost` and `target-missing`; exposes `preview(row)`. Hooks: `data-test` `restore-preview`, `restore-refusal`, `restore-retirement`, `restore-counts`, `restore-advisory`.
- Host `DesignBaselinesView.vue`:
  - quick rows render `<template v-else-if="row.kind === 'data_only'">` with 预览恢复 (`aria-label` "预览恢复记录 #{capture_seq}") before 删除记录;
  - `<QuickRestoreReviewDialog v-if="projectId" ref="restoreReview" :key="projectId" :active :project-id @access-lost="loseArchiveAccess" @target-missing="loadHistory(page)">`; `previewRestore(row)` calls its `preview(row)`.
- Requests, through `api.post` only, each with body `{}`: `POST /api/admin/projects/{id}/quick-history/{snapshot_id}/restore-preview` and `POST /api/admin/projects/{id}/quick-history/proposal-retirement`.

##### 3. Contracts

- **Click only.** Mounting, selecting a project and listing history send no preview request. 预览恢复 opens the dialog at once with "正在生成恢复预览…" and sends one POST; 重新预览 starts a new preview. Nothing retries, polls, restores or retires automatically.
- **Preview only.** The dialog always reads "本页只提供恢复预览，不执行恢复；预览不会修改项目设计。" A preview pins a server review but changes no design data. S4c-2b replaces this note with "预览不会修改项目设计；只有在二次确认后才会执行恢复。" and adds the confirmed apply ("C6 S4c-2b").
- **Review token.** `isRestorePreview` checks the review's format: `id` 32 lowercase hex, `token` 64 lowercase hex, `expires_at` a string. The composable then drops `review` and keeps only `expires_at` as `expiresAt`. The token is never stored in reactive state, rendered, persisted or sent. The server keeps the review for 600 s; a new preview by the same administrator supersedes it, and closing the dialog does not revoke it. S4c-2b adds retention together with its only reader, the apply.
- **Validation.** `isRestorePreview` requires all of:
  - `restore_contract_version === 1` and `project_id` equal to the selected project;
  - `target.id` equal to the selected record, origin scheduled or restore_protection, `capture_seq` a positive safe integer, string `created_at` and `source_revision`, a 64-hex `content_hash`; a 64-hex `logical_result_hash`;
  - nine `tables` rows in server order, each with four safe-integer counts ≥ 0; `rebound` items with a known table and a safe-integer key, and for every table exactly `rebound` such items;
  - `retirement_count` 0..5000; known exclusion and advisory codes;
  - comparison roles current → planned, valid `summary` and `overall_summary` counts, string change ids, forms whose `change_ids` all name changes in the result, string warnings;
  - the review format above.

  Anything else shows "恢复预览结果与所选记录或预期格式不符，未显示；请重新预览。" and nothing from that response.
- **Publication.** A result is published only within the lifetime its request started in. These increment the lifetime: closing (关闭, the header X or Esc), a new preview (重新预览 included), a project or `active` change (`flush: 'sync'`), `crf:auth-expired`, a cross-tab `crf_token` storage event, a session-generation change seen before or after a request, and scope disposal. The header X and Esc go through `:before-close="close"`, the same synchronous `close()` as the footer button: Element Plus 2.13.2 emits `update:modelValue(false)` only in `afterLeave`, after the leave animation (`use-dialog.mjs`), and a result settling during that animation must not land in the closing dialog. Removing the dialog (`v-if`) still runs Element Plus's unmount cleanup: the focus trap returns focus to the element focused before opening, and the body scroll lock is released about 200 ms later (`use-lockscreen` `onScopeDispose`). `@update:model-value="close"` stays as a fallback. A late preview success or failure publishes nothing: no content, alert, toast or emit. Each departure also clears the dialog, which renders only while it has a target (`v-if="target"`, like the host's detail dialog), so no hidden `role="dialog"` stays in the page. `preview()` on an inactive page sends nothing.
- **Content**, in five sections; all text goes through interpolation (no `v-html`):
  1. 恢复目标: "{origin}快照 #{capture_seq}，创建于 {created_at}（UTC）；采集时设计版本 {shortRevision}，设计校验值 {shortDigest}。"; "这次审阅约 10 分钟内有效（至 {expires_at}，UTC，以服务器为准）。本页目前只提供预览，不执行恢复。"; the restore replaces the project basics (name, trial name, protocol number, CRF version) and the design tables below with the snapshot's content; the full `logical_result_hash` in `<code>`.
  2. 逐类变化: a scrollable, labelled table of the nine tables × four counts; a legend for each column (保留 needs the same key, for child tables the same parent, and for 访视-表单关联 also the same form, as in `design_restore_plan._same_identity`; 改号重建 rows are already counted in 按快照新建 and 删除); the rebound keys per table in a collapsed `<details>`, or "没有需要改号重建的记录。".
  3. 差异明细: direction current → after restore (新增 exists only after the restore, 移除 no longer exists after it; counts are difference items, not objects); "共 {total} 项差异：{comparisonCountText(overall_summary)}。"; the warnings; the shared groups, collapsed.
  4. Agent 共享定义变更提案: `restoreRetirementText(retirement_count)`. The review binds the exact proposal set, so the count is what the restore would reject; 0 reads that there are no such proposals.
  5. 不会恢复的内容: the five exclusion labels. Advisories follow as warning alerts.
- **Refusals.** `describePreviewRefusal` classifies by code; the S3a matrix owns the statuses. 重新预览 appears only where a new preview can change the outcome: the kinds `proposals`, `retry_later`, `not_pinned` and `malformed`, and after a valid preview.
- **Retirement step.** It appears only after a `proposals` refusal.
  - 作废过期提案… opens `ElMessageBox.confirm`, which names the scope (proposals expired more than 2 h, still pending or approved and unapplied), the terminal rejection, the Agent audit, the unaffected proposals and the 5000-per-call limit. Cancel sends nothing.
  - A confirmed click sends exactly one POST `{}`. A second click while confirming or sending is ignored. Each run clears the previous counts and failure text when its POST is sent (after the confirmation and the departure check), so a later failed or malformed run never shows earlier counts as current; a cancelled confirmation keeps them.
  - A valid result shows "本次作废 N 条。", then "过期超过 2 小时、仍待作废的提案：X；项目中待失效的提案（含未过期的）：Y。" (5001 reads 超过 5000 条), then the next step:
    - `repreview` when Y ≤ 5000: "待失效的提案已不超过 5000 条，可以重新预览恢复。";
    - otherwise `again` when X > 0, which offers 再次作废过期提案…;
    - otherwise `blocked`, with no button: wait until the proposals are more than 2 h past expiry; pending, unexpired proposals whose project content has not changed since they were made can also be rejected by the owner in Agent 授权. `agent_access_service.decide_change` refuses approved (409), expired (410) and stale-baseline (409) proposals, so the text names these conditions.
  - The step never re-previews by itself.
- **Late retirement.**
  - A departure during the confirmation sends nothing and warns "项目 #{id} 的过期提案作废请求未发送：确认期间本页已切换或关闭". A confirmation cancelled after a departure warns nothing.
  - A departure while the POST is in flight publishes nothing in the dialog. One toast names the project and the outcome:
    - "项目 #{id} 的过期提案作废已完成（本次作废 N 条）；结果返回前本页已切换或关闭";
    - "…请求被拒绝，未作废提案；…" for any 4xx;
    - "…结果未确认；结果返回前本页已切换或关闭，可回到该项目再次执行以查看剩余数量" otherwise.
  - These toasts appear even after the dialog has unmounted. This departs from S4b-2's `if (!disposed)`: the dialog is keyed per project, so disposal usually means a project switch, and a write's outcome must not vanish.
- **Access and missing records.**
  - 403 on either POST clears the dialog, toasts "恢复预览被拒绝：…" or "过期提案作废被拒绝：…" and emits `access-lost`. The host's `loseArchiveAccess()` then clears the project and the list, which removes the dialog.
  - A 401 for a token that is still the stored one takes the session path instead: `_checkStatus` removes `crf_token` and dispatches `crf:auth-expired` before it rejects, so the dialog is already cleared when the failure arrives. A preview is then dropped silently; a retirement gets the late toast "项目 #{id} 的过期提案作废请求被拒绝，未作废提案；结果返回前本页已切换或关闭". Neither toasts "被拒绝：…" nor emits `access-lost`; the application shell handles the expired login. If the same tab renewed the token while the POST was in flight (`_storeRefreshedToken` updates the known token without a new session generation), the 401 arrives without the event and is handled like 403.
  - `QUICK_SNAPSHOT_NOT_FOUND` emits `target-missing`, and the host re-reads the current history page (`loadHistory(page)`).
- **Table slot.** Element Plus's table column renders its default slot once with `row = {}` into `.hidden-columns` and copies a fragment's children there (`table-column/index.mjs`). The quick-row actions are a two-button fragment, so they are guarded by `v-else-if="row.kind === 'data_only'"`. An empty row matches neither branch and adds no hidden "#undefined" buttons.
- **Messages.** Refusals and retirement failures appear inline as warning `el-alert`s. Only access loss and late outcomes also toast.

##### 4. Validation & Error Matrix

Preview, by `describePreviewRefusal` kind:

| Case | Kind | Behavior |
|---|---|---|
| 200 valid | — | Content shown; 重新预览 |
| 200 failing `isRestorePreview` | malformed | "恢复预览结果与所选记录或预期格式不符，未显示；请重新预览。"; nothing shown; 重新预览 |
| 403 (or a 401 without `crf:auth-expired`) | access | Dialog cleared; toast; `access-lost` |
| 401 for the still-stored token | — | `crf:auth-expired` clears the dialog first; nothing published, no toast, no `access-lost` |
| `RESTORE_PROPOSAL_LIMIT_EXCEEDED` | proposals | "{message}。恢复会使项目中全部待审批或已批准、尚未应用的 Agent 共享定义变更提案失效，包括尚未过期的，一次最多 5000 条；可以先作废过期超过 2 小时的提案，再重新预览。"; retirement step; 重新预览 |
| `COMPARISON_LIMIT_EXCEEDED` | too_large | Fixed text naming the 20,000-item and 8 MiB limits, that the record cannot be restored for now (目前不能恢复这条记录, as the limit also depends on the current design), no truncation and no forced restore; no 重新预览 |
| `QUICK_SNAPSHOT_NOT_FOUND` | target_missing | "{message}。这条记录可能已被自动清理或删除；页面会重新读取当前页列表。"; `target-missing`; no 重新预览 |
| Codeless 404 | project_missing | "项目不存在或已进入回收站，不能预览恢复。"; no 重新预览 |
| `SNAPSHOT_LIMIT_EXCEEDED`, `RESTORE_PLAN_INVALID`, `SNAPSHOT_INVALID`, `SNAPSHOT_SCHEMA_UNSUPPORTED`, `RESTORE_SCHEMA_UNSUPPORTED`, `BASELINE_INTEGRITY_FAILED` | cannot_restore | "{message}。原因不是暂时繁忙，页面不会自动重试，也没有强制恢复的途径。"; no 重新预览 |
| `RESTORE_REVIEW_STALE`, `BASELINE_BUSY`, `RESTORE_REVIEW_LIMIT_EXCEEDED` | retry_later | "{message}。页面不会自动重试。"; 重新预览 |
| `RESTORE_REVIEW_FAILED` | not_pinned | "{message}。"; 重新预览 |
| Any other status, an empty message, or transport loss | not_pinned | "恢复预览未完成，未取得审阅凭据：{message, or 请求失败, or 连接中断或无法读取服务器响应}。页面不会自动重试，请重新预览。" |
| Close (关闭, header X, Esc), new preview, project or `active` change, auth event, silent session change or unmount while in flight | — | Late result discarded silently; X and Esc close at once through `before-close` |
| `preview()` while inactive | — | No request |

Retirement:

| Case | Behavior |
|---|---|
| Confirmation cancelled | Nothing sent; the button is usable again and 重新预览 returns |
| 200 valid | Count lines and next step |
| 200 failing `isRetirementResult` (`retired` 0..5000, `remaining` and `proposal_count` 0..5001, `remaining ≤ proposal_count`) | "作废已返回，但结果格式不正确，未确认作废数量；页面不会自动重试，可再次执行以查看剩余数量。" |
| 409 `BASELINE_BUSY` (lease or SQLite busy, before any write) | "{message}。未作废任何提案；页面不会自动重试。" |
| Codeless 404 | "项目不存在或已进入回收站，未作废提案。" |
| 500 `PROPOSAL_RETIREMENT_FAILED` | "{message}。页面不会自动重试。" (the server text asks to run it again to see the remaining count) |
| Other 4xx (422, the 413 body cap) | "作废请求被拒绝，未作废提案：{message}。" |
| Other 5xx, an empty message, or transport loss | "作废结果未确认（{message, or 请求失败, or 连接中断或无法读取服务器响应}）；页面不会自动重试，可再次执行以查看剩余数量。" |
| A later run | The earlier counts and failure text are cleared when its POST is sent; a cancelled confirmation keeps them |
| 403 (or a 401 without `crf:auth-expired`) | Dialog cleared; toast "过期提案作废被拒绝：…"; `access-lost` |
| 401 for the still-stored token | `crf:auth-expired` clears the dialog first; one late toast "…请求被拒绝，未作废提案；结果返回前本页已切换或关闭"; no `access-lost` |
| Second click during the confirmation or the POST | Ignored; one confirmation, one POST |
| Departure during the confirmation, then confirm / cancel | Not sent; warning toast naming the project / no toast |
| Departure (including the header X or Esc) while the POST is in flight | One toast with the outcome, naming the project |

Known limits:
- The review token is not retained; S4c-2b adds retention with the apply. A pinned review stays valid on the server for up to 600 s after the dialog closes, unless the same administrator previews again. Resolved in S4c-2b: `{ review_id, token }` is held in a non-reactive closure until the apply settles; the validity line then reads "…须在有效期内确认恢复；过期后需要重新预览。".
- Times are the server's UTC strings, not localized.
- The preview is a point-in-time plan; S4c-2b's apply rechecks it (`RESTORE_REVIEW_STALE`).
- Retirement acts on all of the project's long-expired proposals, not on the selected record.
- The S4a-2 session limit applies: a request in another tab of the same origin renews the token and resets the dialog.
- Handoff to S4c-2b: `close()` runs the full `discard()`, and so does that cross-tab renewal reset. An apply's pending or unknown state (H-1) cannot survive either, so S4c-2b must block closing (关闭, X and Esc through `before-close`) while an apply is pending or unknown, or move that state to the host; an apply outcome must never be dropped silently. Resolved in S4c-2b by the first option: the dialog is locked while sending or unknown, and a lifetime end (including that renewal reset) reports the outcome in one toast naming the project.
- Reopening within about 200 ms of a close (for example Esc, then Enter on the returned focus) can leave the reopened dialog without the body scroll lock: each open mounts a new `el-dialog`, the new instance finds the shared `el-popup-parent--hidden` class still present and does not take ownership, and the closed instance's pending cleanup then removes it. Cosmetic (the page behind the dialog can scroll); it applies equally to 关闭 and to any `v-if`-mounted Element Plus dialog.

##### 5. Good / Base / Bad Cases

Good: an administrator previews quick record #9, reads the nine table counts, the current → restored differences, that no proposals are affected and the five exclusions, then closes; nothing changed. Base: the preview is refused with `RESTORE_PROPOSAL_LIMIT_EXCEEDED`; one confirmed retirement leaves at most 5000 proposals to retire, and 重新预览 then succeeds. Bad: keep the token in state or render it; retire or re-preview automatically; retry busy; show part of a malformed preview; publish a late preview after a project switch; drop a late retirement outcome silently; put a multi-button fragment in an `el-table-column` slot behind a bare `v-else`.

##### 6. Tests Required

- `quickHistoryLabels.test.js` (node):
  - the label maps equal the backend Literals and `DifferenceCounts` fields parsed from the schemas, and are frozen;
  - `isRestorePreview` accepts scheduled, protection and empty previews, and rejects the 38 variants of `invalidRestorePreviews()` (`tests/component/quickRestoreFixtures.js`), each failing exactly one check;
  - refusal classification for every code, a codeless 404, 401/403, other statuses, an empty message and transport loss; the too-large text says 目前不能恢复这条记录;
  - retirement text for 0 and N; result ranges and the 5001 text; `describeRetirement` priority and lines, with the full blocked text and its owner-rejection conditions; failure texts, including an empty message;
  - the server constants parsed from the backend services (`REVIEW_SECONDS`, `MAX_RETIRABLE_PROPOSALS`, `RETIREMENT_BATCH`, `RETIREMENT_MARGIN`, and `COUNT_CAP = MAX_RETIRABLE_PROPOSALS + 1`) drive the boundary accept/reject checks, and every hour, batch and limit number in the restore texts (the proposal refusal, all three next steps, the confirmation and the dialog) must equal them, plus 约 10 分钟; the `remaining` bound is implied by `remaining ≤ proposal_count ≤ 5001`;
  - a source guard over the composable, dialog and groups component: no `v-html`, `fetch(`, `XMLHttpRequest`, `sendBeacon`, `WebSocket`, `EventSource`, browser storage, `console.` or `.token`. The composable must hold exactly one `import { api, getApiSessionGeneration } from './useApi.js';` and the two backtick POSTs; once those three are removed, no `useApi` reference and no `api` identifier may remain in the three files, so aliases, other quotes or extensions, dynamic imports, destructuring, optional chaining, computed access, passing `api` on and other methods all fail. The theme variables exist in `main.css`. S4c-2b extends this guard to the apply POST, the lookup GET, the cache clear and the closure hold ("C6 S4c-2b").
- `designBaselineComparison.test.js`: `COMPARISON_COUNT_LABELS` keys plus `total` equal `DIFFERENCE_COUNT_KEYS`; `comparisonCountText`; the colour and source guards include `DesignComparisonGroups.vue`.
- `QuickRestoreReview.spec.js` (120 tests):
  - opening and content: one POST `{}`, the dialog open at once; full content texts, including the 保留 legend's 访视-表单关联 clause; empty rebound and advisory; collapsed groups with per-instance anchors; the token absent from the DOM, setup state and storage writes;
  - validation and lifetime: 38 malformed responses; an inactive page; reopening blank; a newer preview replacing an in-flight one, with the old request unable to end the new one's loading; seven departures with a late preview, and a late 403; the header X and Esc with the real transition (`global.stubs.transition = false`) while a preview is in flight, for a late result and a late missing record: closed at once, nothing shown, no `target-missing`; after X / Esc, focus returns to the element focused before opening and the shared body scroll lock (`el-popup-parent--hidden`) is released (the test first waits out earlier dialogs' 200 ms unlock timers);
  - refusals: every kind, with and without 重新预览; the 401 session path (token removed, `crf:auth-expired`, then the rejection): cleared silently;
  - retirement: confirmation text; cancel, which leaves the button usable; one POST; again, blocked and repreview; double click; a retry clearing an earlier failure; a failed or malformed run after `again` showing no earlier counts, and a cancelled second confirmation keeping them; six failure texts; three malformed results; 403; the 401 session path with its one late toast; seven departures during the confirmation (toast naming the project) and seven during the POST; the header X and Esc with the real transition during the POST; cancel after a departure; four late outcomes after 关闭.
- `QuickRestoreReviewHost.spec.js` (6 tests): row actions per kind, with no hidden "#undefined" copies; click → one POST and no history read; target missing re-reads the current page; 403 clears the selection and removes the dialog; a project switch rebuilds the dialog and drops the late preview; KeepAlive leave and return clears without a new request.
- `DesignBaselinesView.spec.js` and `QuickHistoryDeletion.spec.js`: quick rows read 查看设计 / 预览恢复 / 删除记录. The absent-entry regex becomes `^(恢复|确认恢复|清理快速|保存策略)`, because S4c-1's `预览恢复` branch is now present.
- Comparable component coverage must not decrease. Component mounts are not live-browser evidence.

##### 7. Wrong vs Correct

Wrong: keep the review token in the composable "for the later apply". Correct: check its format, keep only `expires_at`, and let S4c-2b add retention together with its only reader.

Wrong: a `<template v-else>` holding several buttons inside an `el-table-column` default slot. Correct: Element Plus renders the slot with `row = {}` and copies fragment children into `.hidden-columns`; guard the fragment with a condition an empty row fails (`v-else-if="row.kind === 'data_only'"`).

Wrong: after a proposal-limit refusal, retire and re-preview automatically. Correct: one confirmed POST per click; the counts decide the next step; re-previewing is the administrator's click.

Wrong: discard a late retirement result silently, like a late preview. Correct: a retirement is a write; report its outcome in one toast that names the project.

Wrong: rely on `@update:model-value` to learn that the header X or Esc closed the dialog. Correct: Element Plus emits it only after the leave animation; route X and Esc through `before-close` to the same synchronous `close()` as the footer button, so nothing settles into a closing dialog.

#### C6 S4c-2b Second Confirmation, Apply and Outcomes

##### 1. Scope / Trigger

After a valid preview, the restore dialog offers 确认恢复…. That opens an inline second confirmation, and each confirmation sends exactly one apply POST. The dialog then shows one of four outcomes:

- completed: the server receipt;
- not applied: a closed refusal table;
- busy on the first attempt: the administrator may re-confirm with the same request;
- unconfirmed: sticky, resolved only by read-only lookups.

After a confirmed restore the host refreshes its reads; after an unconfirmed one it re-reads the receipts.

This is a frontend-only consumer of the accepted S3b-2b apply (matrix above, "C6 S3b-2b") and the S3b-3 lookup ("C6 S3b-3 Restore Route, Receipt Lookup and List"); there is no backend, API or schema change. It takes over:

- the S4c-1 receipt-refresh handoff;
- the S4c-2a token-retention and close-lock handoffs;
- S4c-2a backlog B3: a cross-tab renewal must not drop an apply outcome;
- the S4b-1 default-focus backlog.

It also fixes F-2: neither the host alert nor the quick-detail hash line says that restore is unavailable any more. Evidence in this slice is component mounts only; the isolated live walk was S4d (C6 task `research/s4d-progress.md`).

##### 2. Signatures

- `quickHistoryLabels.js` (pure):
  - `RESTORE_PROJECT_FIELD_LABELS` is frozen. It holds the ten `PROJECT_RESTORE_COLUMNS` keys (`design_restore_plan.py`) in server order, with the labels `ProjectInfoTab.vue` uses: 项目名称, 版本号, 数据库类型, 试验名称, CRF版本, CRF版本日期, 方案编号, 筛选号格式, 申办方, 数据管理单位.
  - `isRestoreReceipt(value)` accepts only the closed `RestoreReceipt`:
    - a 32-hex `request_id`;
    - string `committed_at`, `actor_username` and `resulting_revision`;
    - `target` as in `isRestoreReceiptItem` (both use `isReceiptTarget`);
    - `protection` with a 32-hex `id` and a 64-hex `content_hash`;
    - `retired_proposals` 0..5000;
    - `detail` with `receipt_version === 1` and `restore_contract_version === 1`, a 32-hex `review_id`, a string `source_revision`, `protection_capture_seq` a safe integer ≥ 1, a 64-hex `logical_result_hash`, `detached_pointers` ≥ 0, and `tables` keyed by exactly the nine restore tables, each with the four safe-integer counts ≥ 0.
  - `isOwnRestoreReceipt(value, { requestId, targetId, reviewId })`: a valid receipt whose `request_id`, `target.id` and `detail.review_id` all equal this page's request.
  - `describeApplyFailure(failure, { attempt })` returns `{ kind: 'refused', repreview, message }` or `{ kind: 'busy' | 'access' | 'unknown', message }`.
  - `describeOutcomeLookupFailure(failure)` returns `{ kind: 'access' | 'not_committed' | 'unknown', message }`.
- `useDesignBaselines.js` exports `newRequestId()`: 32 lowercase hex characters from `crypto.getRandomValues`. The formal capture and the apply share it.
- `useQuickRestoreReview({ projectId, active }, { onAccessLost, onTargetMissing, onRestored, onOutcomeUnknown })` also returns `phase`, `outcome`, `notice`, `checking`, `checkMessage`, `locked`, `canConfirm`, `startConfirm`, `cancelConfirm`, `apply` and `checkOutcome`:
  - `phase` is `null` (review), `'confirm'`, `'sending'`, `'unknown'`, `'refused'` or `'done'`;
  - `outcome` is `{ message, repreview }` in `unknown` and `refused`, and the receipt in `done`;
  - `locked` is true when `phase` is `sending` or `unknown`.
- `QuickRestoreReviewDialog.vue`:
  - also emits `restored` and `outcome-unknown`;
  - title: 预览恢复 (review), 确认恢复 (confirm, sending) or 恢复结果 (otherwise), then `：快速记录 #{capture_seq}`;
  - `:show-close="!locked"` and `:close-on-press-escape="!locked"`, alongside `:before-close="close"` and `@update:model-value="close"`;
  - `data-test` hooks `restore-confirm`, `restore-sending`, `restore-unknown`, `restore-apply-refusal`, `restore-done` and `restore-busy`.
- `useQuickRestoreReceipts` also returns `reload()`: reset, then read page 1 if `active`. `QuickRestoreReceipts.vue` exposes it.
- `QuickHistoryControls.vue` exposes `refreshIfOpen()`, which is `load(page.value)`. `load` returns at once unless the card is expanded and the page is active.
- Host `DesignBaselinesView.vue`:
  - `ref="controls"` on the status card and `ref="receipts"` on the receipts;
  - the dialog gains `@restored="onRestored"` and `@outcome-unknown="receipts?.reload()"`;
  - `onRestored()` increments `comparisonContextVersion`, then calls `loadHistory(1)`, `loadProjects(projectPage)`, `receipts.reload()` and `controls.refreshIfOpen()`.
- Requests, through `api.post` / `api.get` only:
  - `POST /api/admin/projects/{id}/quick-history/{snapshot_id}/restore` with body `{ review_id, token, request_id }`;
  - `GET /api/admin/projects/{id}/quick-history/restores/{request_id}`;
  - plus one `api.clearAllCache()` per confirmed commit.

##### 3. Contracts

- **Entry.** 确认恢复… is a danger button. It appears only in the review phase, with a valid preview and no preview in flight. It opens the confirmation step and sends nothing.
- **Confirmation step.**
  - The footer offers only 返回审阅 and 确认恢复. The header X and Esc still close the dialog, as in the review.
  - Content: "确认恢复到快速记录 #{n}", then seven lines:
    1. "整个项目设计将替换为所审阅快照中的内容，包括项目基本信息的 10 个字段：{the ten labels joined by 、}。"
    2. The protection snapshot: a restore-protection snapshot is saved first, cleanup never deletes it, and it can be restored back.
    3. What stays unchanged: the project number, its position in the list, the Logo and uploads, the owner and the lifecycle state (for example the recycle bin).
    4. Browser-local layout and drafts are not in the snapshot.
    5. `restoreRetirementText(retirement_count)`.
    6. Editors open in other browsers or tabs keep unsaved input but must reload before saving.
    7. This restore does not run retention cleanup.
  - The step closes with "确认后只发送一次恢复请求；结果确认前不能关闭本窗口，页面不会自动重试。".
  - Focus:
    - Entering the step focuses 返回审阅, through the button's exposed `ref`.
    - There is no Enter handler, so Enter activates the focused 返回审阅.
    - 返回审阅 returns to the review and focuses 确认恢复….
- **Token hold.**
  - `{ review_id, token }` lives in one non-reactive closure variable, `held`. It is set when a valid preview is published, and it is never rendered, put in reactive state or persisted.
  - The apply body is `{ ...held, request_id }`.
  - `held` is dropped by a new preview, any lifetime end, a definite refusal, an unconfirmed outcome (so nothing can be re-sent) and success. A first-attempt busy keeps it.
- **Request id (H-1).** Each review gets one request id. `newRequestId()` mints it at the first 确认恢复 click, frozen together with the project, target and review ids. A re-confirmation after a first-attempt busy sends the identical path and body, with the same id. The server replays a committed request rather than restoring twice.
- **Send.** 确认恢复 sends exactly one POST and enters `sending`. The dialog reads "正在恢复…结果返回前不能关闭本窗口，页面不会自动重试。", and the footer holds only a loading 正在恢复. The page never sends, re-sends or retries an apply by itself.
- **Outcomes (M-2).**
  - A 200 is success only when `isOwnRestoreReceipt` holds. Any other 200 (malformed, or naming another request, target or review) is unconfirmed: "恢复请求已返回，但结果与这次恢复不符或格式不正确。"
  - Failures go through `describeApplyFailure`, which classifies by status first:
    - any 5xx is unconfirmed, including `RESTORE_APPLY_FAILED` even though its server text says nothing changed, and so are transport loss and unreadable responses;
    - a 4xx means "not applied" only if it is in the closed table (§4).
  - `RESTORE_REVIEW_UNUSABLE` and `BASELINE_BUSY` count only on the review's first attempt. On a later attempt with the same id they cannot prove that the earlier attempt did not commit, so they are unconfirmed.
- **Completed.**
  - Every confirmed commit runs `api.clearAllCache()` first, whether it came from the POST or a lookup and whether the page is current or late: the restore changed the design and the project row.
  - In the current lifetime, phase becomes `done`, the review and request are dropped, and the footer offers only 关闭. Then `restored` triggers the host refresh.
  - The dialog shows five lines:
    - "项目设计已恢复为{origin}快照 #{capture_seq} 的内容：{actor} 于 {committed_at}（UTC）提交。"
    - "恢复前的设计已保存为恢复前保护快照 #{protection_capture_seq}，自动清理不会删除它。"
    - "恢复后的设计版本 {shortRevision}，设计校验值 {shortDigest(logical_result_hash)}；{没有 Agent 共享定义变更提案失效。 | N 条 Agent 共享定义变更提案已失效。}"
    - the other-tabs reload line;
    - "请求编号 {request_id}。"
- **Not applied.**
  - Phase becomes `refused`, with a warning alert showing the message. The review and request are dropped.
  - 重新预览 is offered only where `repreview` holds, which excludes a codeless 404 and `RESTORE_PLAN_INVALID`. 关闭 is always offered.
- **Busy (first attempt).**
  - The dialog returns to the review (phase `null`) and keeps the review, the token and the request.
  - A warning alert `restore-busy` reads "{message}。未执行恢复，页面不会自动重试；审阅仍在有效期内时可以再次确认恢复（沿用同一请求编号）。"
  - The entry button now reads 再次确认恢复… and opens the same confirmation step.
- **Unconfirmed (M-3).**
  - Phase becomes `unknown`, and it is sticky. The token is dropped, so nothing can be re-sent; the request is kept.
  - The panel shows:
    - the heading 恢复结果未确认, with the message as an error alert;
    - a note: the page sends no further apply, never reads a server error or a lost connection as 未执行, and counts the outcome as confirmed only when it finds this restore's receipt or the server states there is none; until then the dialog cannot be closed and no other record can be previewed; 查询恢复结果 only reads;
    - a polite status line: "正在查询恢复结果…" or the last lookup's message.
  - On entering this phase, the dialog emits `outcome-unknown` (the host re-reads the receipts) and runs one automatic lookup. Each 查询恢复结果 click sends one GET; a click while a lookup is in flight is ignored.
  - Lookup results:
    - a matching receipt means completed;
    - a coded 404 `RESTORE_REQUEST_NOT_FOUND` means not applied: the server's text, with 重新预览 offered;
    - a 403, or a 401 that did not end the session, means access loss; a 401 for the still-stored token takes the session path (see Access);
    - a 200 that does not match: "查询到的完成记录与这次恢复不符或格式不正确，恢复结果仍未确认；可以稍后再次查询，或重新加载页面后在恢复回执中核对。";
    - anything else: "查询未完成（{服务器返回 N：message | message}）。恢复结果仍未确认，可以稍后再次查询；也可以重新加载页面，之后在恢复回执中查看。"
  - A lookup never sends a POST.
- **Close lock.** While the phase is `sending` or `unknown`:
  - there is no header X, and Esc is ignored;
  - `close()` refuses, whether it comes from the footer, `before-close` or the `update:model-value` fallback, and 关闭 is not rendered;
  - `preview()` refuses, so 预览恢复 cannot replace the state.

  The modal overlay covers the host, so no host action runs meanwhile. Lifetime ends still apply: a project or `active` change, auth events, a session change and unmount. They are handled as late outcomes.
- **Late outcomes.** After a lifetime end nothing is published in the page; instead, one toast names the project.
  - If the POST was still in flight:
    - completed (the cache is still cleared): "项目 #{id} 的恢复已完成；结果返回前本页已切换或关闭，可在恢复回执中查看";
    - not applied: "项目 #{id} 的恢复未执行（{failureText}）；结果返回前本页已切换或关闭";
    - unconfirmed: "项目 #{id} 的恢复结果未确认；结果返回前本页已切换或关闭，可回到该项目在恢复回执中查看是否已完成".
  - If the phase was `unknown`, the departure itself warns "项目 #{id} 的恢复结果仍未确认；本页已切换或关闭，可回到该项目在恢复回执中查看是否已完成". A late lookup publishes nothing, except that a matching receipt still clears the cache and toasts the completion.

  This resolves the S4c-2a handoff and B3: a cross-tab renewal, or any other reset, can still end the dialog's lifetime, but an apply outcome is never dropped silently.
- **Access.** A 403, or a 401 that did not end the session (no `crf:auth-expired`), is access loss:
  - on the apply, only when it carries no code. It means definitely not executed: the dialog is cleared, a toast reads "恢复未执行：{text}", and the dialog emits `access-lost`. A coded 401/403 on the apply is unconfirmed;
  - on the lookup, with or without a code. The dialog is cleared with the departure toast that the outcome is still unconfirmed, then a toast reads "恢复结果查询被拒绝：{text}", and the dialog emits `access-lost`.

  A 401 for the still-stored token takes the session path instead. `_checkStatus` removes `crf_token` and dispatches `crf:auth-expired` before it rejects, so the dialog's lifetime has already ended when the rejection arrives:
  - on the apply, the rejection is a late outcome: one toast "项目 #{id} 的恢复未执行（{failureText}）；结果返回前本页已切换或关闭";
  - on the lookup, only the departure toast appears; there is no "…被拒绝" toast and no `access-lost`.
- **Classification scope.** Only the failure of the apply POST or the lookup GET itself is classified. Once a response has arrived, an exception while handling it propagates to the caller and is never read as transport loss. This includes an exception from the host's `restored` listener: Vue rethrows it from `emit` in development builds, because no `app.config.errorHandler` is set; production builds log it and continue. The dialog stays 恢复已完成 and no lookup starts. The automatic lookup is started with `void`, so such an exception there surfaces as an unhandled rejection in the console, not as a hidden `checkMessage`. The `outcome-unknown` listener is not isolated in the same way: it runs before the automatic lookup starts, so in a development build a throwing listener skips that lookup, while 查询恢复结果 still works. The host's only listener, the receipts `reload()`, does not throw synchronously: `reset()` only assigns state, and `load()` is `async`, so its failures are rejections.
- **Host refresh after a confirmed restore.** These run after the cache clear; no host read runs while the POST is in flight.
  - `comparisonContextVersion` is incremented.
  - `loadHistory(1)` shows the new protection snapshot.
  - `loadProjects(projectPage)` re-reads the project list.
  - The receipts `reload()`: a new lifetime that respects `active`, which amends the S4c-1 click-only clause.
  - The status card re-reads its current page only if it is expanded.
- **Host refresh after an unconfirmed outcome.** Only the receipts `reload()`; the dialog's lookup is the other read.
- **Copy (F-2 and review).**
  - The host alert reads "…本页可查看快速记录、逐条永久删除，或预览后经二次确认恢复到某条快速记录，实际运行情况…".
  - The quick detail reads "可恢复设计校验值（不含项目列表位置与 Logo 等文件引用，仅用于核对内容）：". The restorable hash drops only `project.order_index` and `asset_references` (`design_quick_codec._restorable_hash`).
  - The review note reads "预览不会修改项目设计；只有在二次确认后才会执行恢复。".
  - The validity line reads "这次审阅约 10 分钟内有效（至 {expires_at}，UTC，以服务器为准），须在有效期内确认恢复；过期后需要重新预览。"
- **Messages.** All text goes through interpolation (no `v-html`). Refusals, busy and unconfirmed appear inline; only access loss and late outcomes also toast.

##### 4. Validation & Error Matrix

Apply, through `describeApplyFailure`; `attempt` is this review's send count:

| Case | Outcome | Text / behavior |
|---|---|---|
| 200 own receipt | completed | Cache cleared; the five lines; `restored` |
| 200 malformed, or another request, target or review | unconfirmed | "恢复请求已返回，但结果与这次恢复不符或格式不正确。" |
| 413 `BASELINE_LIMIT_EXCEEDED`, 404 `RESTORE_REVIEW_NOT_FOUND`, 409 `RESTORE_REVIEW_STALE`, codeless 422 (request format) | not applied, 重新预览 | "{message}。未执行恢复，页面不会自动重试。" |
| 413 `RESTORE_PROPOSAL_LIMIT_EXCEEDED` | not applied, 重新预览 | "{message}。未执行恢复，页面不会自动重试；重新预览后可以先作废过期超过 2 小时的提案。" |
| 422 `RESTORE_PLAN_INVALID` | not applied, no 重新预览 | "{message}。未执行恢复；原因不是暂时繁忙，页面不会自动重试，也没有强制恢复的途径。" |
| Codeless 404 | not applied, no 重新预览 | "项目不存在或已进入回收站，未执行恢复。" |
| 409 `RESTORE_REVIEW_UNUSABLE`, attempt 1 | not applied, 重新预览 | "{message}。未执行恢复，页面不会自动重试。" |
| 409 `BASELINE_BUSY`, attempt 1 | busy | Back to the review; 再次确认恢复… with the same request |
| `RESTORE_REVIEW_UNUSABLE` or `BASELINE_BUSY`, attempt ≥ 2 | unconfirmed | "服务器返回 409：{message}。" |
| Codeless 403, or a codeless 401 without `crf:auth-expired` | access | Dialog cleared; toast "恢复未执行：{message}"; `access-lost` |
| 401 for the still-stored token | late outcome (session path) | `crf:auth-expired` clears the dialog first; one toast "项目 #{id} 的恢复未执行（{failureText}）；结果返回前本页已切换或关闭"; no `access-lost` |
| Any 5xx: `RESTORE_APPLY_FAILED`, `RESTORE_APPLY_INVALID`, `RESTORE_OUTCOME_UNKNOWN`, 507 `RESTORE_STORAGE_FULL` and others | unconfirmed | "服务器返回 {status}：{message, or 请求失败}。" |
| 409 `RESTORE_REQUEST_CONFLICT`; a coded 401 / 403; 400, 429, any unlisted code, or a code under a different status | unconfirmed | Same text |
| Transport loss, unreadable response, non-JSON 200 | unconfirmed | "连接中断或无法读取服务器响应。" |
| Double click on 确认恢复 | — | One POST (phase guard) |

Lookup, through `describeOutcomeLookupFailure`:

| Case | Behavior |
|---|---|
| 200 own receipt | Completed, as above |
| 200 malformed or not this request | Stays unconfirmed; the mismatched-lookup text |
| 404 `RESTORE_REQUEST_NOT_FOUND` | Not applied; the server's text; 重新预览 |
| 403, or a 401 without `crf:auth-expired` (coded or not) | Departure toast (still unconfirmed), then "恢复结果查询被拒绝：{message}"; `access-lost` |
| 401 for the still-stored token | `crf:auth-expired` clears the dialog with the departure toast; no "…被拒绝" toast, no `access-lost` |
| Codeless 404, busy, 5xx, other statuses, transport loss | Stays unconfirmed; "查询未完成（…）。…" |
| Second click while a lookup is in flight | Ignored; one GET |

Departures:

| When | Behavior |
|---|---|
| During the confirmation step | As in the review: cleared silently, nothing sent |
| Close attempt (header X, Esc, 关闭, `before-close`, `update:model-value`) or 预览恢复 while sending or unknown | Refused; nothing changes |
| Project change, deactivation, `crf:auth-expired`, cross-tab `crf_token` event, silent session change or unmount while the POST is in flight | One late toast per outcome: completed, not applied or unconfirmed |
| The same, while unknown | One "…仍未确认…" toast. A late lookup publishes nothing and emits no `access-lost` (a failure, a refusal and a mismatched record alike), except that an own receipt clears the cache and toasts the completion |

Known limits:
- No live-browser evidence in this slice; the later isolated S4d walk covered two restore round trips and old-page refusals (C6 task `research/s4d-progress.md`), not the post-settle focus.
- A lookup's 404 `RESTORE_REQUEST_NOT_FOUND` proves only that this request had not committed when the lookup ran. Leases are in-process (`design_baseline_state_service.py`). No read starts while an apply holds the exclusive lease, and a lookup during an admitted apply's slot wait answers 409 `BASELINE_BUSY`, but a POST that the server has not yet admitted could still commit afterwards. The dialog's 未执行 therefore means "not committed at lookup time"; the receipts list remains the record. This is accepted S3 server behavior that no frontend change can close.
- After a first-attempt busy, the review stays usable only until it expires (about 10 minutes). A 再次确认恢复… sent after expiry meets 409 `RESTORE_REVIEW_UNUSABLE`. On attempt 2 that reads as unconfirmed, not as 未执行, so the administrator sees 结果未确认 and the automatic lookup, which normally settles as not applied with 重新预览.
- A page reload or tab close while sending or unknown leaves only server state. The receipts list, and the protection snapshot's detail, show a committed restore, but the page keeps no local record of the request id, so a lookup needs this dialog.
- The S4a-2 session limit still resets the dialog on a cross-tab renewal. The outcome is then reported by a toast and does not stay in the panel.
- Request ids are unique per administrator (`uq_design_restore_request_identity`), so the lookup finds only this administrator's request; another administrator's restore appears only in the receipts.
- Times are the server's UTC strings.
- The receipts' `reload()` reads nothing while inactive. The host calls it only from a current outcome.
- A restore from another tab or by another administrator does not refresh this page; outside this page's own outcomes, S4c-1's point-in-time list still applies.

##### 5. Good / Base / Bad Cases

Good: an administrator previews #9, chooses 确认恢复… (focus lands on 返回审阅) and then 确认恢复. One POST later the dialog reads 恢复已完成, naming protection snapshot #10, version r41 and the request id. History page 1 shows the protection snapshot, the receipts list the restore, and the project list is re-read.

Base: the first POST meets `BASELINE_BUSY`, and 再次确认恢复… resends the identical body. Or the POST times out: the dialog stays locked as 结果未确认, and the automatic lookup finds the receipt and shows 恢复已完成.

Bad:
- treat a 5xx as rolled back;
- re-POST automatically, or mint a new id on re-confirmation;
- keep the token in reactive state;
- let the dialog close while the outcome is unknown;
- confirm through a message box that focuses the danger button;
- skip the cache clear on a late commit;
- refresh receipts with `refresh()`, which a manual read in flight silently swallows.

##### 6. Tests Required

- `quickRestoreApply.test.js` (node, 9 tests):
  - `isRestoreReceipt` and `isOwnRestoreReceipt`: scheduled and protection targets; each of the three identities must match;
  - the 26 single-defect receipts of `invalidRestoreReceipts()`;
  - the `RestoreTable` keys and the `le=5000` cap read from `schemas/design_quick_restore.py`;
  - `describeApplyFailure` for every row of the matrix, with exact messages, including attempt 2, coded 401/403, 429, 400, code/status mismatches and transport loss;
  - `describeOutcomeLookupFailure`;
  - the backend code/status pairs parsed from the services and router;
  - `RESTORE_PROJECT_FIELD_LABELS`, pinned to `PROJECT_RESTORE_COLUMNS` and to the `ProjectInfoTab.vue` labels.
- `quickHistoryLabels.test.js` (node):
  - the number pin includes the proposal-limit apply text;
  - the source guard now requires, each exactly once, the useApi import, the preview, retirement and apply POSTs, the lookup GET, `api.clearAllCache();` and `held = { review_id: review.id, token: [SECRET] };`, plus exactly one `let held = null;`;
  - after those are stripped, nothing may reference `useApi`, a bare `api` or any token access;
  - `held` must never reach reactive state or the returned object.
- `QuickRestoreApply.spec.js` (86 tests), dialog:
  - confirmation:
    - the entry and the full step text, with focus on 返回审阅; Enter does not confirm, and 返回审阅 returns focus to 确认恢复…;
    - no entry while loading or refused;
    - the exact retirement count;
    - a restore-protection target (a re-repair) completes with the same receipt;
  - sending:
    - one POST with the review id, the token and a random 32-hex request id, also under a double click. The two clicks are dispatched in the same tick, so the second reaches the phase guard. An awaited second click would land on the old 确认恢复 element after the footer has swapped it for the loading 正在恢复 button, and that unmounted instance no longer emits;
    - the lock while sending: no header X; Esc, the close events and `preview` refused;
    - the token absent from the DOM, component state and storage, and never re-sent after an unconfirmed outcome;
  - results:
    - success;
    - a 200 naming another request, target or review, or malformed, is unconfirmed;
    - every refusal row, with and without 重新预览;
    - a first-attempt busy with the identical re-confirmation, then busy or unusable on the second attempt reads unconfirmed;
    - a new preview after a stale refusal, or after a first-attempt busy, brings a new review and a new request id. The id that busy kept for the same review is dropped with it;
    - 403, and the 401 session path (one late 未执行 toast);
  - unconfirmed:
    - six statuses: transport loss, 500, 507, `RESTORE_REQUEST_CONFLICT`, 502 and an unlisted code. Each is locked, runs one automatic lookup, emits `outcome-unknown` and clears no cache;
    - a lookup that finds the receipt;
    - not committed;
    - five unresolved lookups (busy, codeless 404, 500, transport loss, a mismatched receipt), each with one GET per click; a same-tick double click sends one GET (an awaited second click would hit the disabled loading button, which Vue Test Utils skips);
    - a lookup 403; the lookup's 401 session path, with only the departure toast, no "…被拒绝" toast and no `access-lost`;
  - lifetime ends, six departures (every lifetime end except 关闭, which is refused while locked):
    - while the POST is in flight, for each late outcome (completed, not applied, unconfirmed): exactly one toast, with the cache cleared only for completed;
    - while unknown: one still-unconfirmed toast. A late lookup failure (500), refusal (403) or mismatched record shows nothing, clears no cache and emits no `access-lost`; a late matching receipt still clears the cache and toasts the completion;
  - result-handling exceptions, with the composable mounted directly: a host refresh error after the apply's own receipt, and after a lookup's own receipt, propagates to the caller. The phase stays `done` and no further lookup is sent; the lookup-side test also checks that `checkMessage` stays empty.
- `QuickRestoreApplyHost.spec.js` (9 tests):
  - success: the cache clear before the host GETs; history page 1, projects and receipts each read once; no status read when collapsed; no lookup; the comparison context +1; the receipt listed;
  - with the status card expanded, a second status GET;
  - no host GET while the POST is pending;
  - unconfirmed: only receipts plus one lookup;
  - after KeepAlive leave/return or A→B→A while unknown, 读取恢复回执 shows the receipt and only one POST was sent;
  - restoring back through the protection (M-4 c, a re-repair). The first restore, of #9, names protection snapshot #10, and only the refreshed list shows row #10. After 关闭, the administrator previews and confirms #10 from that list. The second POST targets #10 with a new review id and a new request id. Its done text names 恢复前保护快照 #10 as the restored content and #11 as the new protection, and history page 1 is read once more;
  - the F-2 host copy.
- `QuickRestoreReceipts.spec.js` (33 tests): `reload()` drops the shown list and a read in flight, then reads page 1 in a new lifetime; while inactive it reads nothing.
- Updated: `QuickRestoreReview.spec.js` (the review note; the token test now names the closure retention), `QuickHistoryControls.spec.js` (F-2 host alert), `DesignBaselinesView.spec.js` (F-2 detail line).
- Shared non-spec helpers:
  - `quickRestoreHarness.js` holds the S4c-2a dialog helpers and the host helpers `quickRow`, `selectProject`, `previewButton` and `REVISION`;
  - `quickRestoreFixtures.js` holds the receipt builders and `invalidRestoreReceipts()`.
- Mutation probes (temporary script, all reverted): each must fail at least one suite. They cover:
  - outcome classification: a 5xx read as not applied; the first-attempt rule dropped, or a second busy kept as busy; each identity check removed;
  - automatic sends: after an apply 404, or after a lookup 404;
  - the token in reactive state or rendered;
  - cache: no clear, or no clear on a late commit;
  - unconfirmed handling: a reset on unknown; the id regenerated on re-confirmation; the lock removed; the automatic lookup removed; a mismatched lookup accepted;
  - toasts: the late completion or the still-unconfirmed toast removed;
  - confirmation: the step skipped; the focus not moved;
  - refresh wiring: `reload()` ignoring `active`; each host refresh call removed; the outcome-unknown wiring removed; `refreshIfOpen` a no-op;
  - guards and lifetimes (fix round): the apply phase guard reduced to the token check; the lookup's in-flight guard removed; the request id kept by `discard()`, with or without the reset on completion; a late lookup failure still classified;
  - classification scope (fix round): the apply's, or the lookup's, result handling moved back inside the request `try`.

  The fix-round run re-ran every probe against the final code (36 in all). After the Opus delta check, the 10 probes that run the host spec were run again with the rewritten re-repair test, plus MF3d. Three mutants are expected to survive and are documented instead of tested:
  - dropping the request-id reset on completion alone (MF3c), or on a refusal alone (MF3d, added after the Opus delta check): every path out of 恢复已完成 or 未执行 passes through `discard()`, and `request` is read only when a confirmation is sent or while the outcome is unknown;
  - dropping the lifetime check before the mismatched-lookup text (MF5): the stale text is written after the departing lifetime's reset, while the dialog is not rendered, and the next `preview()` (through `discard()`) or lookup clears it before anything can show it. This mutant is unobservable through the dialog rather than strictly equivalent: the composable's returned `checkMessage` holds the stale text until then.
- Comparable component coverage must not decrease. Component mounts are not live-browser evidence.

##### 7. Wrong vs Correct

Wrong: trust a 5xx text such as "恢复未完成，未做任何修改" and offer a fresh apply. Correct: classify by status first; only the closed 4xx table means not applied. Everything else is unconfirmed until a receipt or `RESTORE_REQUEST_NOT_FOUND` settles it.

Wrong: mint a new request id when the administrator re-confirms after busy. Correct: one id per review, with an identical path and body, so the server can replay instead of restoring twice.

Wrong: let 关闭, X or Esc discard an unknown outcome, or move it into host state. Correct: lock the dialog while sending or unknown; on a lifetime end, report the outcome in one toast that names the project.

Wrong: ask for the second confirmation with `ElMessageBox.confirm`, which focuses its confirm button, so Enter restores. Correct: an inline step that focuses 返回审阅.

Wrong: clear the read cache only when the page is still current. Correct: every confirmed commit changes the design and the project row; clear the cache before any later read, current or late.

Wrong: refresh the receipts with `refresh()`. A manual read in flight holds the one-read guard, so the refresh is dropped and the older result can publish. Correct: `reload()` starts a new lifetime first.

Wrong: keep the receipt check and the host notification inside the request's `try`. An exception from the host's `restored` listener (rethrown by `emit` in development builds) is then caught as a transport failure, so a completed restore reads 结果未确认 and starts a lookup. Correct: put only the `await` in the `try`, and handle the response after it.

---

### 19. Administrator Historical Differences and Word Revision Summary

#### 1. Scope / Trigger

C3 owns same-project captured-design comparison, the administrator comparison UI and an independent Word revision summary. Synchronize this contract when modifying comparison DTOs/readers, matching/order/impact/filter/count semantics, report generation or the archive-host lifecycle. C2 (§18) still owns persistence/originals/leases; C6 owns quick capture/project restore, C7 owns sealed-set production/read authorization, and C8 owns system recovery. No new migration, persistent identity, live-edit/merge/restore API, Agent change or scheduler is introduced here.

#### 2. Signatures

- `design_history_reader.py`: frozen `CapturedDesignRecord(design, info, column_widths_json)`, `make_captured_record(design, *, record_id, label, created_at, kind, origin, storage_source, column_widths=None, asset_hash=None, artifacts=())`; `CapturedRecordReader.read(record_id) -> CapturedDesignRecord`; `compare_history_records(reader, before_id, after_id, *, project_id, form_id=None, category=None)`.
- `design_comparison_service.py`: `compare_design_records(before, after, *, form_id=None, category=None) -> ComparisonResult`; no DB, files, capture, rendering or writes. C6 can pass a validated coherent ephemeral current capture; C7 readers can serve the original captured project after live-project purge without querying live Project existence in the pure layer.
- Dedicated current-admin GET routes under `/api/admin/projects/{project_id}/design-baselines`: `/comparison` and `/comparison/report`, registered before `/{baseline_id}`. Closed query: required `before_id` / `after_id` (lower-hex32), optional `form_id` / `category`, optional `result_hash` (lower-hex64). `/report` requires `result_hash`; both routes reject duplicate/unknown query keys. Category is `semantic|layout|order|delivery`.
- Frontend `DesignBaselineComparison.vue` / `useDesignBaselineComparison({projectId, active, rows, page, contextVersion}, onAccessLost)` owns selection/result/report state; `comparisonGroups(result)` de-duplicates shared details, `formatComparisonValue(value, present)` preserves null/empty/absent. Since C6 S4b-2 the selection admits quick records: a pair with a quick side reads `/design-history/comparison`, the returned kinds must match the selection, and the Word report stays formal-only (§18 C6 S4b-2). `DesignBaselinesView` synchronously advances `contextVersion` across every project/active departure, even when A→B→A coalesces before child render.
- `design_revision_report_service.py`: `render_revision_report(result) -> bytes`; independent in-memory DOCX text/tables, using existing python-docx and C2's bounded seekable package sink. Response uses fixed safe filename, DOCX media type, SHA-256 in the existing opt-in `X-CRF-Original-SHA256` transport header and `Cache-Control: no-store`. This header does not turn the report into an archived original.

#### 3. Contracts

1. Reuse §18 preflight/fresh protected `archive_scope` admission. GET holds a short physical read snapshot established before current token/admin/project reads and no writer transaction; compare/download repeats authorization per request. `LiveBaselineReader` checks exact project membership, snapshot/layout hashes, complete pair indexes and actual retained-original size/hash through C2's verifier before comparison. It never reads current design/Logo or regenerates originals. Ordinary owner/Agent access stays denied; no product/private exchange inventory changes.
2. Producer validation preserves schema1 IDs/case/nulls/legacy design values, refuses forged content hashes and incomplete/invalid artifact indexes, and derives capabilities from `kind`, not origin. `layout_mode` is `server_automatic|explicit|uncaptured`. Quick inputs have no independent layout/assets/originals; compare common persisted design including orientation/annotations, but label uncaptured files/independent widths unavailable rather than deletion/corruption. The original C2/C3 API/report routes accept only formal pairs. Since C6 S4b-2 the comparison selection also admits quick records and sends any pair with a quick side to the C6 S1b composed read API (§18 C6 S1b Read Extension; frontend rules in §18 C6 S4b-2); the Word report stays formal-only. The S4a-1 host list and quick details may display both kinds. The dedicated C6 S1b composed read API (§18 read extension) also validates persisted data-only quick records; it is not a quick producer. Pure full-set readers remain the C7 handoff. C6 restore preview (§18 C6 S3a) is a pure adapter caller: `make_captured_record` wraps the current capture and the planned graph as `c6-current`/`c6-planned` with fixed internal labels, an empty created_at, kind `data_only`, placeholder origin `scheduled`/storage `live_history` and no widths/assets/artifacts. Those IDs are nonhex, never persisted and never reader-resolvable, and the placeholders claim no history. The C6 DTO strips C3 record metadata and the display `result_hash`, replaces the uncaptured-layout warning with its exclusions, binds its own logical result hash, and counts its whole DTO against the 20,000-item/8 MiB budget (413).
3. Same-table/parent row keys are a practical matching basis, always `unverified`, never proof of continuous identity. OID/attribute contradictions are `ambiguous`; remapped IDs stay additions/removals, with same-OID/similar/parent-conflicting candidates flagged rather than merged. A matched row's OID confidence is shared by attribute and relative-move items, so an order-only filter cannot remove its ambiguity or uncertain count. OIDs and labels are context/evidence only, never automatic fallback identity. Unchanged rows still retain the global caveat. Index unmatched evidence once; do not scan all candidate pairs.
4. Compare semantic and persisted layout attributes through explicit schema descriptors. Relative order uses matched-row increasing-subsequence analysis (O(n log n)), not numeric ordinal equality; inserted/deleted rows do not move every following row. Preserve each existing surface's NULL ordering: units/field definitions follow their SQLite library lists (NULL-first), codelists follow their NULL-last query, forms retain Word's999999 sentinel, and codelist options retain Word's+infinity/NULL-last even when actual ordinals exceed999999. Other compared ordinal columns are non-nullable. Project-list ordinal is separate. Shared library changes occur once and carry the union of before/after affected form IDs, including legacy `field` dependencies and visit-form links. Build only direct graph memberships, freeze them, then share the parent's same immutable `frozenset` for every option; never copy `options × affected forms` before result-budget checks. Form groups reference change IDs, never duplicate global totals.
5. Closed result: `contract_version=1`, `project_id`, `before`/`after` record metadata (distinct content/layout/asset/original hashes and capabilities), explicit `filters`, filtered `summary`, `overall_summary`, ordered `changes`, union `forms`, `warnings`, `result_hash`. Changes expose entity/key/OID/label, operation/category/attribute, before/after plus presence flags, affected forms, section and matching basis/confidence. Null, empty and absent remain distinct. Form filtering retains no-form/global/unplaced changes; category filtering applies explicitly. Counts measure difference items, not unique objects or sum of form groups. Returned metadata must not alias reader-owned state.
6. `result_hash` is SHA-256 over canonical UTF-8 JSON of the entire normalized result excluding that hash. UI and Word use the same service/pair/direction/filters; report requests bind the displayed hash and revalidate, never silently change contract or pair. Start/end are selected comparison endpoints, not chronological claims: reverse selection is supported, never reordered by creation time, and neutral endpoint/value labels govern additions/removals. File-byte hash differences are delivery changes, not semantic/regulatory evidence. Report text uses plain text, visibly escapes invalid XML controls and creates no user links/fields, file paths or external renderer input. Its exclusively generated unmerged table rows populate only their own XML cells; do not use a whole-table `row.cells` projection per appended row in python-docx1.0.1. It does not edit archived documents or promise byte-identical report rendering across app versions.
7. Budgets: schema1 input limits remain50,000 cumulative rows /32MiB UTF-8 per snapshot. Complete comparison caps20,000 change items /8MiB canonical UTF-8 output; query string caps4096 bytes; report sink caps16MiB before write/seek/truncate. Budget failures reject the whole operation, never truncate, evict history or change ordinary export. These are finite safety limits, not latency guarantees: the cell-construction regression does not measure all python-docx/lxml grid-lookup costs. Raising limits requires total-render scaling and protected-reader duration checks, not only `_Cell` counts. No new environment variables/dependencies/runner/build command.
8. Archive comparison state is local to its host. Preserve explicit selected metadata through history pagination, but invalidate pair/filter results and pending downloads on changed inputs. Uninterrupted project/auth/active/disposal generations own callbacks, error/finally updates and download publication; deactivation/session loss must clear sensitive state, not just prevent a late assignment. Interpolate user text, never `v-html`.

#### 4. Validation & Error Matrix

| Input/state | Required outcome |
|---|---|
| Missing/stale browser auth or Agent bearer / current non-admin |401 /403 before pair disclosure; no-store |
| Missing/recycled project or foreign/missing live record |404, no foreign data; ordinary owner helper unchanged |
| Unknown/duplicate query, malformed ID/hash/filter, report missing hash |422 safe message without echoed values |
| Unsupported snapshot schema / mismatched displayed result hash |409 `SNAPSHOT_SCHEMA_UNSUPPORTED` / `COMPARISON_RESULT_CHANGED` |
| Pure cross-project pair / wrong project returned by a reader |422 `COMPARISON_PROJECT_MISMATCH` /404 `COMPARISON_RECORD_NOT_FOUND` |
| Missing/corrupt retained originals |500 `BASELINE_INTEGRITY_FAILED`, no re-render/replacement |
| Incomplete/invalid producer record |422 `COMPARISON_RECORD_INVALID` or the existing codec/layout domain error |
| Query/result/item/report budget exceeded |413 `COMPARISON_LIMIT_EXCEEDED`, no truncated success |
| Any successful compare/report |No design/history DML, no original-byte change; same normalized filter/count/hash |

#### 5. Good / Base / Bad Cases

- Good: one dictionary option changes, shared across two forms; one difference references both forms, full/filtered counts stay truthful and Word describes the displayed result.
- Base: identical captures return zero design differences with identity/capability caveats; formal byte differences alone remain delivery changes.
- Bad: match equal OIDs after ID remap as a rename; mark quick missing files as deleted; compare raw ordinals after insertion; count shared changes once per form; render current design on report/original download; export after changed pair/filter with an old result.

#### 6. Tests Required — Assertion Points

- `test_design_comparison.py`: every category, reverse/identical/null/blank/OID/ambiguous/remapped identity, relative insertion/move, shared impact/library/visit/legacy, synthetic quick/formal/full-set and C6 pure-preview use.
- `test_design_comparison_bounds.py`: evidence-index call bound rather than quadratic scans, parent rebinding, no metadata alias, explicit layout provenance, reused-field/form-layout collision, closed artifact limits, schema/filter/cumulative output and reader project boundaries.
- `test_design_comparison_regression.py`:512-form/512-option no-change fan-out shares one immutable parent impact object, no Cartesian membership copies; actual `get_option_labels` proves NULL/1000000→999998 order transition and reverse diff, while form999999 compatibility remains unchanged. Real library repository/SQLite queries verify unit/field-definition NULL-first and codelist NULL-last before/after reindexing; OID-changed moves retain ambiguity and uncertain counts in forward/reverse and order-only views.
- `test_design_comparison_api.py`: current admin versus owner/Agent/anonymous/role/auth-version loss, exact-project rejection/no disclosure, closed/duplicate query, retained integrity, no DML/original mutation, report hash binding and complete-output failures.
- `test_design_revision_report.py`: normalized pair/direction/count/hash and literal text, no external links, null/empty display, A4/fixed dual widths, invalid XML controls, bounded package writes. Compare dimensions in OOXML twips, not exact unrounded centimeter EMUs. Count real external cell constructions at32/128 same-section differences against a linear bound while checking all row content; timestamps reversed against selection retain neutral start/end headings and values.
- Frontend comparison mount tests must exercise real controls, same query/hash filters, safe text, cross-page selection, pair/filter resets and delayed compare/report/auth/project/deactivation/disposal cases without weakening the existing clock/warning gates. Different-time reversed records must show neutral endpoint labels and unchanged selected direction. Real authenticated desktop/narrow/subpath acceptance and Word/WPS visual rendering remain separate evidence.

#### 7. Wrong vs Correct

```python
# Wrong: equal OID is not an identity bridge and raw ordinals flood insertions.
match = after_by_oid[before_oid]
changed = before.order_index != after.order_index
# Correct: validate captured inputs, retain row-key caveats, compare relative order;
# reader owns authorization/leases; no durable capture or live restore is implied.
result = compare_history_records(reader, before_id, after_id, project_id=project_id,
                                 form_id=form_id, category=category)
report_bytes = render_revision_report(result)  # separate explicit report only
```

---

### 20. Administrator Full-System Backup Sets (C7)

#### 1. Scope / Trigger

C7 produces, reads, transports and retains local sealed full-system recovery sets through one administrator-only manual/daily engine, with a private external control store and policy. It is independent from C6 quick history/restore (cross-stack §18) and C8 whole-system restoration (§21); it is not a product `.db` exchange (§18 rule 8). Sync this contract when changing backup routes/envelopes, private root/control layout, capture/rendering/readers, transport, retention/pins or the archive-host backup panel. No new dependency, daemon, queue or service is added.

#### 2. Signatures

- Backend: `routers/system_backups.py` (`/api/admin/system-backups`), `schemas/system_backup.py` (closed request DTOs, raw caps 256 KiB / policy 64 KiB, `NonNegativeInt` generation), `config.py` (`storage.system_backup_path` / `CRF_STORAGE_SYSTEM_BACKUP_PATH` / `AppConfig.system_backup_root`, default `database-parent/system_backups`), `background_jobs.py` (`start_system_backup_jobs` / `system_backup_available` / `stop_background_jobs` host stop+drain), `main.py` router+lifecycle wiring, services `system_backup_types.py` (`BackupLimits`, `RunIdentity`, `SetDescriptor`), `system_backup_errors.py`, `system_backup_storage.py` (`backup_root`, verified copy/read, pins/leases, exact-tree unlink), `system_backup_control.py` (`ControlStore` external control DB, `Policy`, `Principal`, `claim_manual`/`claim_due`/`save_policy`/pins/`release_pins_with_purpose`/tombstones), `system_backup_manifest.py` (`system-full-v1`), `system_backup_inventory.py`, `system_backup_pairs.py`, `system_backup_service.py` (`run_full_backup`), `system_backup_reader.py` (`open_package`, paged projects/records, originals, pure C3 compare), `system_backup_admin.py` (projections, policy preview binding, bounded ZIP spool), `system_backup_worker.py` (`BackupHost`), `system_backup_scheduler.py`, `system_backup_retention.py` (preview/cleanup/automatic pass, `CLEANUP_PIN_PURPOSE`, `remove_stale_cleanup_pins`), `system_backup_guard.py` + managed-file wiring (`logo_storage_service.py`, `design_baseline_storage_service.py`, `project_clone_service.py`), path helpers `src.utils.readonly_uri` / `src.database.ensure_safe_database_path` (§20 rule 10).
- Frontend: `frontend/src/components/SystemBackupsPanel.vue`, `frontend/src/composables/useSystemBackups.js` (exports `SYSTEM_BACKUPS_BASE`, page size 20, poll interval 5000 ms, download cap 16 GiB + 128 MiB, validators, `useSystemBackups(active, onAccessLost)`), `frontend/src/composables/useApi.js` (`api.downloadSystemBackup(url, writable, {signal,onProgress})`), host `frontend/src/components/DesignBaselinesView.vue` (`<SystemBackupsPanel :active="active" @access-lost>` once).

#### 3. Contracts

1. **Inclusion boundary**: the faithful image is the whole application DB as SQLite backup (all users/accounts/permissions/audit, Agent tables, projects/recycle bin, online revision state/triggers, C6 quick/protection/safety-budget/formal state) plus captured owned project Logos, organization Logos and existing completed formal originals (exact size/hash). Excluded: source/program/temp files, config/environment/server secrets, template targets, import/screenshot/docx temp, orphan/unowned upload files, backup/control/staging/download output. No recursive upload-root copy; legacy values/case/free text/nulls/order are preserved, never authoring-normalized. Product exports/imports/merges/clones still strip private history/Agent/backup boundary as before; a faithful C7 image keeps them.
2. **Private storage/control**: root is service-owned 0700 (trusted UID/root ancestors, no symlinks/FIFOs/hardlinks; refuses a root containing the DB path or overlapping configured upload_path/design_history_path, repository frontend/assets/backend/uploads/backend/src/agent_bridge, or optional CRF_STATIC_DIR; declared program roots use symmetric overlap, rejecting equality, descendants and ancestors. Known import/screenshot temporary paths are under backend/uploads; template targets are never captured but not separately compared, and there is no blanket OS-temp-directory ban. Concurrent same-UID/root namespace or content tampering is excluded from the threat model). Layout `control.sqlite3` (WAL + `synchronous=FULL`), `staging/`, `sets/<lower-hex32>/`, `downloads/`. Control stores policy/due/run/set catalog/pins/tombstones and safe principal identity only, never bearer tokens. Policy default `schedule.enabled=true,time="02:00"` (server OS-local, observed zone/offset recorded separately), `age.enabled=true,days=30`, `size.enabled=false,bytes=null`; generation starts at 0 and CAS-increments on save. Disabled size may keep positive bytes; enabled size with null/nonpositive rejects 400. Manual/daily share one engine; N active captured projects (including unowned; zero active valid) yield exactly N new snapshots + 2N new originals on one frozen captured image with server automatic layout, captured Logo/orientation/annotations; recycled data is retained without regeneration; legacy unrenderable `field` rows fail without source repair.
3. **Lifecycle/provenance/scheduling**: before source snapshot the engine enters B's managed-removal protection (bounded 2 s removal wait; browser/Agent/import DB writes stay live), snapshots the DB through SQLite backup, copies only captured owned files with size/hash/deadline checks, releases protection before rendering, renders frozen pairs via the bounded render slot (330 s wait/300 s pair cap), verifies final staged DB/files/manifest, publishes by same-filesystem move with durable phases (`accepted→capturing→rendering→verifying→publishing→complete`; terminal failed/interrupted/cancelled) and startup reconciliation. Manual origin rechecks current admin/auth_version before capture and completion; scheduled origin uses explicit system provenance (not a real account, no saved token). Manual request binds exact `(actor, request_id, input_hash)`; replay returns 200 same run, changed input 409; host unavailable/disabled returns 409 unavailable; no automatic manual retry after unknown outcome; shutdown drains/terminates and marks nonterminal runs interrupted. Scheduler tick 60 s, startup grace 300 s, durable local-date identity, latest missed day catch-up only, 3 attempts with 30/120 min backoff, no overlap, conservative clock high-water hold + warning.
4. **Reader/manifest/transport**: canonical closed manifest `system-full-v1` with bounded provenance (app/renderer/schema fingerprint/installation id/captured project incarnations/deleted flags/source vs final DB hashes/schedule observations), entry hashes/sizes, sidecars and `records/projects.json` name index (includes recycled/no-record names, exact captured strings; real project incarnation lower-hex32). Sets are immutable and self-contained; readers verify manifest/member/hash/cap/pins and never execute captured SQL or read live Project/design/Logo, so live purge cannot break browsing/originals. Missing `records/projects.json` in old candidates returns explicit `SYSTEM_BACKUP_UNSUPPORTED` only for project name listing. Records/detail expose normalized existing C3 metadata/capabilities and captured column widths; in-set comparison reuses §19 semantics/result hash; report binds displayed `result_hash` or 409 `RESULT_CHANGED`. Originals use `X-CRF-Original-SHA256` and a 64 MiB cap; generated comparison reports return the same header and are capped at 16 MiB (`MAX_REPORT_BYTES`). Full-set ZIP transport spools a pinned set into a private temp using STORE (no whole-file memory or second retained set), exact `Content-Length`, fixed name, 507 when space/limit fails, and cleans owned temp. The manifest app version is read once before sealing; a missing or invalid `frontend/package.json` records `unavailable`, still completes the set, and logs one warning after registration: `system backup recorded without app version: this backup cannot be restored in the application`.
5. **Retention/protection**: independent age-30d/size-off policy (age OR exact-byte cap removes oldest eligible scheduled groups); manual sets are never auto-evicted but explicit confirmed delete is allowed when not protected; latest verified usable set, protection pins/readers/downloads/active ops, automatic-path manual/protection sets, and corrupt/unknown-format sets are protected. Preview binds actor/auth generation/policy/catalog generation/exact candidate lists, expires in 10 minutes, caps 1000 rows/256 KiB (413). Tombstone catalog before exact safe unlink; residual/cleanup-incomplete reported truthfully; warnings propagate; if no safe protection point can be proven deletion is refused with `SYSTEM_BACKUP_NO_SAFE_POINT`; never pre-delete to fit capture; never touch C6 ledger. Cleanup pins use exact purpose `cleanup-latest-good` (`CLEANUP_PIN_PURPOSE`); releasing one retries once on `SystemBackupError` and logs `system backup cleanup pin release failed: reason=<code>` only when the retry also fails (code only, no detail or path). At a normal start under the exclusive lifecycle lock, before the backup host and requests start (after `finish_pair_removals`, before `init_db()`), `remove_stale_cleanup_pins` deletes all leftover pins of exactly that purpose via `ControlStore.release_pins_with_purpose` (other purposes stay); a failure logs `system backup stale cleanup pins not removed: reason=<code or exception type>` and never stops startup.
6. **HTTP/UI**: every route is current browser admin only (anonymous/Agent token 401, ordinary owner 403), every routed success/error has `Cache-Control: no-store`, fixed `{detail, code}` errors (`UNAUTHORIZED`, `ADMIN_REQUIRED`, `SYSTEM_BACKUP_NOT_FOUND`, `BUSY`/`UNAVAILABLE`/`REQUEST_CONFLICT`/`STALE_STATE`/`PREVIEW_EXPIRED`/`PREVIEW_MISMATCH`/`PROTECTED`/`RESULT_CHANGED`, `INVALID_INPUT`, `PREVIEW_LIMIT`/`REQUEST_LIMIT`, `INTEGRITY_FAILED`/`UNSUPPORTED`, `STORAGE_FULL`, `INTERNAL`; body/query overflow uses 413 `SYSTEM_BACKUP_REQUEST_LIMIT`; controlled comparison/snapshot failures use only the exact code/status/fixed-detail table below, while unknown or mismatched domain failures retain generic safe 500). Strict closed query/body, duplicate JSON keys rejected 400 before schema parse, pages 1-based/limit 1..100 (default 20), IDs lower-hex32/hashes lower-hex64, project IDs positive ints (not hex). `/runs/by-request/{request_id}` registered before `/runs/{run_id}`. Panel labels unknown/null storage separately from measured 0, verifies original hash/size against the displayed artifact index and reports selected set/project/record, warnings, zone/clock and unknown outcome without auto-retry; full download is capability-gated on a user-selected writable sink via the streaming helper (abort on cancel/type/length/sink/session change; no Blob/query-token fallback); auth/deactivation/session/reset/disposal clears sensitive selection and aborts in-flight downloads (changing the selected set also aborts).
   **Failure and UI refinements:** manifest reads first reject nonregular/symlink/multilink entries before opening, then retain bounded descriptor/identity/hash checks; publishing reconciliation preserves safe integrity errors, including I/O failures, without blocking startup on a static FIFO. A run's uncataloged `set_id` is valid for active/failed/interrupted status projection: show the run/error with unknown project totals, not a status404 or fabricated usable set. ZIP members use ZIP64-capable streaming headers (wrapper bytes may differ; sealed member bytes/hashes do not). Residual accounting includes known positive tombstones separately from NULL pending work; count each set once across catalog/pending/positive snapshots. Unmeasurable pending remnants emit `SYSTEM_BACKUP_RESIDUAL_UNKNOWN`, with numeric bytes explicitly displayed as a known lower bound, never complete measured0. Policy/cleanup previews display bounded warnings. Cleanup/delete success depends on explicit `removed_ids`, complete/no-residual state and known results; partial/no-op/no-safe-point/refusal/unknown outcomes must not claim success or auto-retry. Confirmed removal cancels a matching selected download and clears its context. Per-row view/download handlers reject mismatched or pending selection (not only disabled DOM buttons); visible choose-first guidance stays accessible. Selecting a set clears old project/record/comparison data and invalidates old project/record-list reads while preserving prior set identity until a new detail installs; the file picker is still invoked from the user action before any awaited read. **Comparison ownership (B4):** in addition to panel/session checks, switching sets or projects, clearing a project or editing either comparison ID invalidates pending comparisons and the displayed result synchronously, even after switching back. Only the owning request can publish its result, show an ordinary error or release the busy flag. Live comparison access loss still clears the panel. Reports use the ordered IDs of the displayed result; discard late downloads and errors after invalidation or installation of another result, even for the same pair. See `frontend/tests/component/SystemBackupComparisonOwnership.spec.js`. The stale callback accepted for the 2026-12-16 handoff was a historical limitation, not a technical PASS; C8 must still bind its own restore review/confirmation independently. Detailed failures, backend coverage decrease and unrun fresh final checks are preserved in `tasks/archive/2026-12/12-16-c7-followups/c8-handoff.md` (under `.trellis/`).

7. **Finite ceilings (approved review bounds, not measured capacity)**: removal wait 2 s; capture phase 600 s; whole run 6 h; render slot wait 330 s / pair render 300 s; DB 8 GiB; set 16 GiB; transport overhead 128 MiB; 100000 final files (all copied/generated members, DB, sidecars, name index and manifest itself); 100000 normalized formal records (all captured completed plus newly generated descriptors); 10000 active projects; canonical manifest 16 MiB (checked before manifest write/publication as well as read/reconcile/retention); closed write body 256 KiB (policy 64 KiB); query string 4096 bytes; preview 1000 rows/256 KiB; 1 GiB free floor + 2× unused C6 protection headroom when target shares DB device (unknown/broken accounting fails closed). No production performance/large-scale claim.
8. **Compatibility/rollback (C7-AC9)**: source/inputs are never mutated; failed capture/render/publication/transport leaves live DB/Logos/existing sets/current external policy intact and leaves only owned private staging; old sources can ignore unknown-format sets; product exchange/import/clone unchanged; no source authoring normalization of carried identifiers; collision/safe-path refusals apply to recovery destinations and set names; C6 quick YAML policy/H2 budget remain separate and untouched. C8 consumes reader/pin/control/manifests for a separately approved restore/maintenance design; no restore endpoint exists in C7.
9. **Explicit non-scope**: whole-system restore (§21), OS/secret/off-host disaster recovery, native Windows/macOS runtime, real browser/file-picker (C5) or production multi-instance/capacity acceptance, power-cut universal guarantees and hostile same-UID protection are not provided/verified by C7 tests.
10. **SQLite path encoding**: engines are built with SQLAlchemy `URL.create` and read-only handles through `src.utils.readonly_uri` (POSIX output `Path(os.path.abspath(path)).as_uri() + "?mode=ro"`, no symlink resolution; `_sqlite_readonly_uri` turns a Windows UNC host into a four-slash `file:////` path); never build `sqlite:///{path}` or `file:{path}?mode=ro` text from a path. Database paths and backup roots containing URI-reserved characters (`?`, `#`, `%41` tested) open the exact file. `main.lifespan` calls `ensure_safe_database_path` exactly once, before startup recovery (not in `get_engine()` or later): it refuses with a logged error and `RuntimeError`, opening, reading, creating or moving nothing, when the configured database path contains `?` (including in a parent directory) and the truncated path before the first `?` (or its resolved target) or its `-wal` or `-journal` is a non-empty regular file, cannot be inspected (any stat error other than not-found), or the truncated path is a dangling symlink; `-shm`, directories and 0-byte files are ignored, and the exact path's contents are not consulted. The single pre-recovery check is deliberate: it stops before automatic recovery or any lifecycle lock/installation marker touches files, and a truncated file that appears after that check must not block opening the exact path later. The refusal message lists both file sets (size and modification time), warns that recent commits may live only in `-wal`, tells the operator to stop the service first and back up those files, and gives one of two instruction texts: normally branches A/B (move the exact set aside and the truncated set into place when the truncated file is the data; move the truncated set aside, or rename the exact set and change `database.path`/`CRF_DATABASE_PATH`, when the exact file is the data); beside `<exact>.crf-recovery-*` files the operator may only move the truncated set away, leaving the exact path and `.crf-recovery-*` files untouched, then start and let automatic recovery finish.

#### 4. Validation & Error Matrix

| Input/state | Required outcome |
|---|---|
| Anonymous / Agent token / non-admin | 401 `UNAUTHORIZED` / 403 `ADMIN_REQUIRED`, no data, no-store |
| Unknown/duplicate query or body key; invalid schedule/age/size/time; malformed IDs/hashes/filter syntax | 400 `SYSTEM_BACKUP_INVALID_INPUT`; comparison IDs/hash require full lowerhex32/64, no whitespace or coercion; enabled-size null/nonpositive never defaulted |
| Request-body/query-string budget exceeded | 413 `SYSTEM_BACKUP_REQUEST_LIMIT`; no-store, fixed safe detail |
| Canonical manifest bytes, final set file count or normalized formal-record count exceeded | 507 `SYSTEM_BACKUP_STORAGE_FULL` before manifest write/usable publication; preserve prior sets |
| Manual request while busy/disabled/unavailable | 409 `SYSTEM_BACKUP_BUSY` / `UNAVAILABLE` / exact replay 200 |
| Stale policy generation / expired or mismatched preview / policy changed | 409 `STALE_STATE` / `PREVIEW_EXPIRED` / `PREVIEW_MISMATCH` |
| Corrupt/missing member, manifest hash drift, unexpected/symlink/nonregular member | 422 `INTEGRITY_FAILED`; set never usable/latest-good and never deleted |
| Missing name index on old set | `UNSUPPORTED` only for project name listing; record/original reads remain |
| No provable safe protection point / protected explicit delete | Existing cleanup-result envelope: nothing removed, incomplete + `SYSTEM_BACKUP_NO_SAFE_POINT` warning / 409 `SYSTEM_BACKUP_PROTECTED` |
| Storage/transfer limit exceeded or same-device reserve unknown | 507 `STORAGE_FULL`; no pre-deletion, no partial set |
| Report result hash mismatch | 409 `RESULT_CHANGED` |

Controlled `SnapshotError` translation is a closed exact code/status table. Use these fixed details, never raw exception text. Unknown codes, unexpected status pairings or other unexpected exceptions retain fixed 500 `SYSTEM_BACKUP_INTERNAL`; every response remains no-store.

| Exact domain code | HTTP | Fixed Chinese detail |
|---|---|---|
| COMPARISON_FILTER_INVALID |422|比较筛选范围无效|
| COMPARISON_PROJECT_MISMATCH |422|仅支持同一项目的历史记录比较|
| COMPARISON_RECORD_INVALID |422|历史记录内容无效，无法比较|
| COMPARISON_RECORD_NOT_FOUND |404|历史记录不存在|
| COMPARISON_LIMIT_EXCEEDED |413|完整差异或修订说明超出处理上限，未返回截断结果|
| SNAPSHOT_SCHEMA_UNSUPPORTED |409|历史记录版本不受支持，请使用兼容版本|
| SNAPSHOT_INVALID |422|历史记录设计数据无效，无法比较|
| SNAPSHOT_LIMIT_EXCEEDED |413|历史记录设计超出处理上限，未执行比较|

#### 5. Good / Base / Bad Cases

- Good: one scheduled run captures all active projects (including unowned), seals a verified set, reader pages recycled names + records after live purge, explicit deletion preserves last-good/manual/corrupt sets, and policy save starts from fresh generation 0 through preview/confirm.
- Base: zero active projects yields a valid DB/files set; a failed next run preserves the previous usable set; cleanup with no safe point removes nothing and warns.
- Bad: copy only `*.db`/WAL without backup; strip Agent/C6 state from a faithful image; re-render missing originals from live state; delete corrupt/unknown sets to satisfy size; treat project integer IDs as incarnation; auto-retry an unknown manual POST; expose raw paths/tokens or whole-file Blob fallback.

#### 6. Tests Required — Assertion Points / requirements→evidence

- Backend focused suites under `backend/tests/`: `test_system_backup_config.py` (default root/env override), `test_system_backup_storage_safety.py` (root layout/trusted ancestors/links/hardlinks/limits/leases), `test_system_backup_control.py` (external control/out-of-business DB, policy generation 0/defaults/CAS, claims/replay/owner, pins/tombstones, WAL+FULL, trusted-directory), `test_system_backup_manifest.py` (canonical/closed/limits/zero+recycled/case collisions), `test_system_backup_guard.py` / `test_system_backup_file_mutations.py` / `test_system_backup_file_publication.py` (removal protection/mutation inventory/exclusive publication), `test_system_backup_inventory.py` / `test_system_backup_pairs.py` / `test_system_backup_capture.py` / `test_system_backup_publication.py` / `test_system_backup_concurrency.py` (owned files, N pairs, zero/unowned/recycled, failures preserve old sets, WAL races), `test_system_backup_reader.py` (verified reader/pins/names index/limits/survive live purge), `test_system_backup_transport.py` / `test_system_backup_api.py` (no-store/auth/closed keys/policy fresh generation 0/preview binding/zip exact length/route order), `test_system_backup_scheduler.py` / `test_system_backup_jobs.py` (OS-local/DST/clock/backoff/disable/drain/startup interruption/automatic retention), `test_system_backup_retention.py` (30d/exact-byte/defaults/previews/pins/readers/last-good/corrupt/unknown/no-safe-point/residual/manual never auto-evicted), and `test_system_backup_integration.py` (5 actual synthetic engine→sealed set→verified reader→FastAPI→retention flows: N active pairs/private state/exchange exclusion/transport, admin no-store + post-live-purge reads, corrupt/last-good protection + automatic pass, failed next run preserving previous usable set, zero-active set + fresh policy generation 0 preview/confirm/reload + closed-query 400); `test_database_path_special_chars.py` covers exact paths with `?`, `#` and `%41` for business/backup engines and readers, `readonly_uri` POSIX/UNC output, `ensure_safe_database_path` allow/refuse cases (truncated main/`-wal`/`-journal` data, uninspectable stat, dangling/link targets, ignored `-shm`/directories/0-byte files, both instruction texts and the recovery-files branch), the single pre-recovery check refusing in `main.lifespan` without markers or lock, `get_engine()` opening the exact file when truncated data appears after start, and a full restore with special-character paths; `test_system_backup_pin_cleanup.py` covers pin-release retry and reason-code log, normal-start removal of only `cleanup-latest-good` pins and cleanup errors never stopping start.
- Frontend: `frontend/tests/systemBackups.test.js` / `useApiSystemBackupDownload.test.js` (validators incl. fresh generation 0, real hex32 identity, streaming abort/session semantics) and `frontend/tests/systemBackupIntegration.test.js` (real composable/useApi transport over synthetic HTTP contract responses: fresh 0 policy preview/save, real hex32 project/record publication, non-hex refusal, unknown storage/warnings/paging, deactivation late-response drop, original hash/index mismatch, full-set ZIP streaming into writable sink without Blob, unknown manual outcome explicit lookup only); component mounts `tests/component/SystemBackupsPanel.spec.js` + `SystemBackupsHost.spec.js`. Node/mount evidence is not a live browser, file-picker or real backend process.
- Requirement→evidence map (honest, not full coverage): C7-R1/AC1 → inventory/capture/manifest/exchange tests + integration `test_should_build_one_verified_set...`; R2/AC2 → pairs/zero/unowned/recycled tests + integration N-pair and zero-active; R3/AC4 → API auth/no-store/closed-key tests + integration purge/no-store; R4/AC3 → scheduler/jobs tests; R5/AC4 → control/API/worker integration replay/lookup; R6/AC5 → guard/file-mutation/capture/publication/concurrency + failed-run integration; R7/AC6 → retention/transport tests + retention integration; R8/AC7 → reader/manifest/transport/API tests; grandparent R9/P-AC7 → C7-R1/R8/AC1/AC6/AC9: manifest/storage safety + exchange/copy/import existing suites (stored-data five checks below); AC8 full build/coverage/independent T/final two perspectives remain task-wide follow-ups.
- Five stored-data compatibility checks: (1) legacy IDs/case/free text/nulls/order preserved — capture/manifest/reader tests (recycled mixed-case name, existing originals, no authoring normalization) + integration; (2) copy/import/restore separation — product export tests + capture integration exchange assertions, C6 restore suites unchanged; (3) case/collision refusal — manifest case-collision/storage/publication collision tests; (4) rollback after failure preserves business data/sets/external policy — publication/capture/retention tests + failed-run integration; (5) legacy/null/order without silent repair — pairs legacy `field` refusal + manifest null/order tests.
- Omissions/limits: whole-system restore (§21), real browser/file picker (C5), native Windows/Word/WPS/macOS, production scale/latency/power-cut, external OS/off-host disaster recovery, concurrent same-UID/root tampering, full-tests/coverage/build comparison (fresh independent T) are NOT RUN / out of scope here.
- Safety-boundary regression requirements: source-root overlap, full lower-hex selectors/hash, exact safe domain translation, request-limit codes and prepublication manifest/final-file/formal-record bounds require negative and positive checks. Equality/overflow may use small immutable file/manifest budgets and the private per-call record-count threshold, but do not represent production-scale 100001-record or 16 MiB-manifest measurements. Overall acceptance separately requires the task's fresh full-suite/coverage/review gates. Template paths are excluded from captured inputs but there is no general arbitrary template/temp-root registry or blanket `/tmp` ban. Report production stays 16 MiB while the existing original/report transport guard stays 64 MiB.

#### 7. Wrong vs Correct

```python
# Wrong: treat integer project IDs as incarnation, copy live WAL/main or strip private tables
# for a faithful image, assume a missing safe point means cleanup may proceed, build SQLite
# URLs/URIs by string interpolation, let a failed cleanup pin release vanish silently, or
# defer/repeat the `?` path check in get_engine().
# Correct: validate trusted private root; snapshot via SQLite backup under removal protection;
# keep manifest/readers pinned and independent of live reads; refuse cleanup without a proven
# protection point and preserve corrupt/unknown sets with warnings; use URL.create and
# readonly_uri; retry a failed pin release once, log its code, and remove leftover
# cleanup-latest-good pins at a normal start under the lifecycle lock; run
# ensure_safe_database_path once in main.lifespan before startup recovery; expose only
# current-admin no-store APIs and a capability-gated streaming download.
descriptor = service.run_full_backup(config, run_id, stop=stop, control=store)
with reader.open_package(set_directory, expected_manifest_sha256=descriptor.manifest_sha256) as package:
    projects = package.list_projects()  # verified reader; no live DB lookup or SQL execution
```

---

### 21. Administrator Whole-System Restore (C8)

#### 1. Scope / Trigger

An administrator returns the running application to a C7 full set or to a protection that an earlier restore saved. The process stays up: it drains, switches, rebinds and serves again. Linux, production mode without reload, one process, one instance, local ext4/XFS/Btrfs; every path component from `/` to the database, upload, history and backup roots is a real directory (no symlinks), owned by root or the service UID and not group/other-writable (sticky directories excepted); full sets use §20's service-owned 0700 root. Require the same installation, exact application version and schema; after an upgrade, earlier full sets stay readable and downloadable and protections are listed only. Database and backup-root SQLite paths follow §20 rule 10, including the single `?` path check in `main.lifespan` before startup recovery. Sync this section when changing the routes, the panel, the phases, the drain, the startup recovery, the configuration binding, the retained-pair limit or the pair-removal rule. Backup sets stay with §20, single-project repair with §18.

#### 2. Signatures

- Backend: `routers/system_recovery.py` (`/api/admin/system-recovery`), `schemas/system_recovery.py`, `main.py` (lifespan, finishing pending pair removals before `init_db()`, access-log filter), `background_jobs.py` (`restart_background_jobs`), and the services `system_recovery_coordinator.py` (`RecoveryCoordinator`), `system_recovery_service.py`, `system_recovery_control.py`, `system_recovery_bootstrap.py`, `system_recovery_startup.py`, `system_recovery_rollback_proof.py`, `system_recovery_retention.py`, `system_maintenance.py`, `system_backup_guard.py` (`recovery_preview_slot`), `system_recovery_verify.py` (`current_app_version`, `ensure_source_compatible`), and path helpers `src.utils.readonly_uri` / `src.database.ensure_safe_database_path` (§20 rule 10; the check runs once in `main.lifespan` before startup recovery).
- Frontend: `SystemRecoveryPanel.vue`, `composables/useSystemRecovery.js`, host `DesignBaselinesView.vue`, maintenance handling in `useApi.js` and `App.vue`, sign-in via `LoginView.vue`.
- Contract test: `frontend/tests/systemRecoveryContract.test.js` reads phases, reason codes and impact fields from both stacks.

#### 3. Contracts

1. **Routes.** `GET /capability`, `GET /protections`, `POST /preview`, `DELETE /reviews/{id}`, `POST /confirm`, `GET /requests`, `GET /requests/{id}`. Current browser administrator only, `no-store`, closed body and query, no duplicate keys, 64 KiB body, no query parameters (4096-byte query limit). `GET` and `DELETE` accept no body fields. The access log drops the query of these routes.
2. **Preview.** Proves an administrator of the backup with the password of that time. The password is never stored, logged or echoed. A wrong proof is 422, never 401. One review per administrator at a time (at most 32 global), valid for 10 minutes. The review binds actor, source, app version, schema, storage paths, reserved login name, the contract version, and the pair a full store will replace when one is announced (its `pair_id` is bound into `contract_digest`). The preview response carries `expires_in_seconds` (server-side remaining seconds; the page sets a relative expiry timer), `impact.required_bytes` / `impact.free_bytes` (the same volume, the one with the least room left; an observation only), `impact.retained_pairs` / `impact.retained_pairs_limit`, and `impact.replaced_protection` (`{created_at}` of the protection that will be deleted, or `null` when fewer than four pairs are kept; the page rejects a missing field, and `null` when `retained_pairs >= retained_pairs_limit`). With four retained pairs the preview names the victim; if an earlier removal is unfinished or more than four pairs exist, preview returns 507 `SYSTEM_RECOVERY_RETAINED_LIMIT`.
3. **Confirm.** Accepted durably before the thread starts: 202 when this call starts the restore, 200 when it returns the existing record. A matching repeat may start an unowned `accepted` request, never a second restore. With four retained pairs, confirm recomputes the victim in its transaction; a changed victim returns 409 `SYSTEM_RECOVERY_REVIEW_MISMATCH` and needs a new preview. A proven start failure may record `aborted_before_switch` and return 409; unresolved acceptance returns `SYSTEM_RECOVERY_OUTCOME_UNKNOWN`. Request items (confirm and `GET /requests`, `GET /requests/{id}`) carry `protection_removed`, true once the files of the protection that this request itself saved are deleted (so it marks the older record, not the restore that caused the deletion); completed and rolled-back records show 回档前保护已自动删除.
4. **Page.** Clear the password field before sending preview. Discard a late preview and cancel its valid review ID once, best effort, only in the same session. Never cancel a submitted review or automatically resend confirmation. A `SYSTEM_RECOVERY_*` refusal (4xx or 507) triggers one `GET /requests/{id}`: only 404 `SYSTEM_RECOVERY_NOT_FOUND` on this lookup means 回档没有开始. Use the matching record if present; otherwise keep the ID and show 结果未确认. 刷新回档状态 reads capability and records again and can repeat the unresolved refusal lookup, never the POST. A late answer cannot overwrite a known result. Same-identity token renewal preserves the preview, request and result; a different session clears them. `LoginView.vue` prevents native Enter submission on keydown so one Enter press sends only one login request. The page warns that accounts deleted or demoted after the backup and changed old passwords work again after a restore (check administrators and disabled accounts at once), and that a request older than 1 minute aborts the restore without affecting the service.
5. **Exclusion.** An in-flight preview (not a published review), a full backup and a restore exclude each other. A new restore is refused while a preview runs.
6. **Phases.** `accepted → admission_closed → quiescent → protection_verified → staged_verified → auth_fenced → switching → verifying → completed`, or `aborted_before_switch`, `rolling_back → rolled_back`, `blocked`. Before the fence a failure or an application stop aborts. After it the switch or its rollback finishes. The pre-fence budget is 1440 s (1800 s overall minus 60 s switch and 300 s verify); the full re-verification just before the fence uses the 300 s verify limit, and a fresh 60 s switch limit starts just before the switch plan is written (at the fence).
7. **Maintenance.** Before maintenance begins, a restore is refused if an ordinary request or a screenshot job has already run for more than 60 s: the service keeps running, nothing changes, the request ends `aborted_before_switch` with log reason `stale_request_ticket`, and the page says to try again later. Long uploads, downloads and Word rendering also trigger this, and anyone who can hold a connection open can prevent restores this way. Once admission closes, queued Word screenshots do not start and fail with a maintenance message; a running one finishes. Pre-restore protection accepts up to 100000 active projects (full sets keep the 10000 limit of §20). Requests get 503 with `recovery_in_progress` or `recovery_blocked` and no details. Allow 180 s for admitted work to drain. Work still running then aborts the restore before the switch and can require an application restart; if a request is still open after the 180 s wait the service stays at the maintenance notice until a restart, with no data change; a wait timeout, a later failed check or (in practice always) an earlier restore leaves retained files that prevent reopening in the same process. Remaining exposure: if port 8888 is reachable directly, an unauthenticated client can cause this by repeatedly opening slow requests (an unfinished upload body or unread response, each younger than 60 s at the check); behind Nginx with its default buffering this is hard (general knowledge, not tested here), but a signed-in user can still do it with many long jobs (for example Word exports of up to 120 s) in the last minute before a restore. Advice: listen on loopback only behind Nginx, restore in a quiet period, and keep server access ready to restart the service. Keep admission closed through the job restart attempt; a logged job restart failure alone does not keep a proven state closed. A maintenance response is not a 401: preserve mounted ordinary-editor drafts without replaying writes. Checking the process lock can fail with `EMFILE`, `ENFILE`, `ENOMEM` or `EINTR` (transient shortages such as too many open files or memory): only that request gets a 503 and admission stays open; any other error or a lost or replaced lock keeps admission closed permanently.
8. **After a restore.** A new generation ends every login, and Agent credentials are revoked, also after a rollback. Projects get new incarnations and revisions. Doubt keeps the service closed.
9. **Startup recovery.** The next start aborts or rolls back an unfinished request. At most two rollback attempts per request, one per process, 600 s each; an interrupted attempt counts. A failed first attempt can leave `rolling_back` / `rollback_pending_restart`; exhaustion means terminal `blocked`. A successful recovery boot (`recovery_audit`) allows sign-in and result reads but no new restore or background jobs until a normal restart. Blocked startup serves neither login nor records. After a fully successful startup recovery (all post-checks and generation reload pass), one warning is logged: `startup recovery finished: outcome=aborted_before_switch data unchanged; one more restart is needed before restore, scheduled backups and automatic snapshots work again` or `startup recovery finished: outcome=rolled_back data returned to the state before the restore and everyone must sign in again; one more restart is needed before restore, scheduled backups and automatic snapshots work again`. The line contains no path, username or request id; a failed post-check or blocked start logs no finished line.
10. **Retention.** At most four pre-restore protections (protection/old-generation pairs) are kept. Each restore registers its own protection before the switch; when four exist, a fifth restore is allowed and replaces one announced protection. The preview and the last confirmation name the protection that will be deleted by its UTC `created_at`; the victim is a leftover of a restore aborted before the switch first, then the oldest pair by `created_at, rowid`, never the restore's own pair or its target (a protection target is never deleted). The victim is bound into `contract_digest`; if it changes before confirmation, confirm returns 409 `SYSTEM_RECOVERY_REVIEW_MISMATCH`. In the same SQLite transaction that records `completed` or `rolled_back`, the victim moves out of the pair/artifact tables into the control table `recovery_pair_removal` (with its request and protection ids). Its files are then deleted: manifest first, then the rest of the protection, `stage`, `old`; each parent directory is flushed, then `removed_at` is set and the row stays as the record. Deletion runs in the coordinator while requests are held, otherwise at the next start in mode `normal` before `init_db()`. Only the fixed names of that pair are deleted; links, hard links, wrong types, foreign owners and other devices are refused, and the log names role and kind only. An unfinished removal refuses new restores with 507 `SYSTEM_RECOVERY_RETAINED_LIMIT` (capability reason `retained_limit`); a restart continues it. A failed bookkeeping step never turns a good restore into a failure; the next normal start retries it, only for the announced pair. A restore aborted before the switch deletes no older protection; its own leftovers are removed at the next normal start. A blocked restore deletes nothing. The replaced protection is deleted after the restore, so it frees no space beforehand. A crash during preview or capture can leave private (0700) full database copies under `recovery/scratch` (`preview-*` or `protection-*`); startup does not sweep them and nothing removes them. A protection manifest that lists the database under `files` is refused as invalid. After a restore, quick-history age cleanup judges age by the current date and keeps each project's newest scheduled snapshot and active preview targets.
11. **Outside a restore.** The business database, project and organization logos and managed history objects switch together under a journal, not a cross-device atomic rename. Backup sets, control database, configuration and secrets are not rewound. Recovery records live in external control, not product exports.
12. **Startup capability.** Before startup recovery, `main.lifespan` runs the single `?` database-path check of §20 rule 10 (a refusal stops startup before any marker, lock or recovery step). Startup has three results: `normal`; `normal_unavailable` (the ordinary application runs and only restore is unavailable; reasons are `unsupported_platform`, `unsupported_filesystem`, `unsafe_path`, `path_overlap` or `initialize_failed`); and `blocked` (the whole application serves the maintenance 503). An installation that never used restore is not blocked by an unsuitable layout (foreign-owned, group-writable or symlinked ancestors, overlapping paths), a failed first initialization, a half-made backup control file or unrelated entries in the backup root; apart from finishing pending protection removals on a normal start (rule 10) and removing leftover `cleanup-latest-good` pins from the backup control database (§20 rule 5), startup deletes no files, and once disk space returns restore becomes available on a later start. Exception: on Linux, a relative or absolute database, upload, history or backup path that passes through a symlink that cannot be resolved blocks the whole application even if restore was never used (mount the disk and restart); a disk mounted directly at the configured path, or a link that points exactly at the mount directory (the empty directory still exists when the disk is missing), cannot be detected and would open as a new empty installation, so the disk must be mounted before the service starts (`RequiresMountsFor` in systemd is the usual way). Startup stays blocked when recovery state exists or cannot be ruled out: recovery tables, markers, reserved names, unreadable data, a link whose target is missing (for example an unmounted disk), or an incomplete control file next to existing backups. A partial first initialization blocks and is not repeated silently; on a 2 MiB test volume, about 208–312 KiB free at the first start blocked even after space was freed, while 200 KiB or less and 320 KiB or more did not block. Operator advice: ensure clearly more free space (at least some MiB) on the data and backup volumes before the first start after the upgrade; there is no in-app way out of this state. On a supported installation the first start writes `.crf-recovery-installation.json` beside the database and binds tokens to the new generation, so earlier logins are rejected and users sign in again once; installations without restore keep their sessions. Independently of the startup result, `GET /capability` reports `version_unknown` at the lowest priority (only when no session, retained-limit, restart-required or busy reason applies) when the current application version cannot be confirmed from `frontend/package.json` (missing, invalid JSON, missing/empty/non-string version); `POST /preview` and `POST /confirm` then return 409 `SYSTEM_RECOVERY_UNAVAILABLE` (`无法确认当前应用版本，暂时不能回档`), while `GET /protections`, `GET /requests` and `DELETE /reviews/{id}` keep working. `ensure_source_compatible` returns 422 `SYSTEM_RECOVERY_UNSUPPORTED` when a source manifest `app_version` is `unavailable`, or when the current version cannot be confirmed; `unavailable` never matches.

**Space and reference checks** (`system_recovery_service.py`, `system_recovery_storage.py`, `system_recovery_rollback_proof.py`):

- Read and close the retained-pair count in the control database before sampling free space. Size the live `-wal` before the main database so a checkpoint cannot hide transferred pages. For referenced project, organization and history logos, retry the inventory once; refuse if metadata is still missing or unreadable, the file is not regular, or size is zero or above 5 MiB. Preview checks metadata, not logo contents. Drained capture verifies the actual files.
- Group simultaneous allocations by device. Take the larger of two complete moments, including control, metadata and plan allowances where applicable: (1) protection plus live database scratch (main + WAL), with current H2 headroom on the database device; (2) protection plus staged target and rollback workspace, with joint current/target H2 headroom on the database device. On the backup/scratch device compare the target verification database copy plus margin against the later staging/plan and rollback needs, even when scratch shares a device with uploads or history. These allocations do not all coexist. Rollback scratch includes the main database, twice the sizes of `-wal`, `-shm` and `-journal`, and a margin.
- Add **1 GiB per allocating device**, including a separate backup/scratch volume, once per device. Estimates assume 4 KiB allocation blocks and independent free-space figures; larger blocks, thin provisioning and shared backing pools are not covered. This is not a reservation. Ordinary activity after preview may cause refusal before the switch: check again before protection, staging and fencing.
- A large credential-revocation journal can exceed that floor after an interrupted rollback. On one volume the journal itself plus twice its size for proof can use 1 GiB at about 342 MiB of journal growth (estimate, not a hard limit). The `scratch_space_missing` check precedes `begin_rollback_attempt`: the refusal spends no additional attempt. Once the system owner has safely made space available, a restart can resume with the remaining attempt. This does not reset prior attempts or authorize deleting recovery files.

#### Before go-live: limits operators must know

1. Do not expose port 8888 directly; listen on loopback behind Nginx. Otherwise a client without a login can make a restore time out and leave the service in maintenance until a restart with no data change, and behind Nginx a signed-in user can still do it with many long jobs; restore in a quiet period with server access ready, and note that a request older than 60 s makes a restore refuse without an outage (rule 7).
2. Accounts deleted or demoted after the backup and changed old passwords work again after a restore; check administrators and disabled accounts at once (rule 4, rule 8).
3. At the first start after the upgrade, users sign in again once. Leave at least some MiB free on the data and backup volumes, otherwise a partial first initialisation can block the whole application with no way out inside it (measured window about 208 to 312 KiB free) (rule 12).
4. Mount disks before the service starts (`RequiresMountsFor` in systemd). A link that points exactly at the mount directory, or a disk mounted directly at the data directory, is not detected when missing and the application opens an empty database (rule 12).
5. A restore needs exactly the same application version and schema; after an upgrade, older full sets can only be viewed and downloaded (rule 1).
6. Every directory above the data must be owned by root or the service account (the installation path must belong to the service account or root) and not group- or other-writable, sticky directories excepted; otherwise restore and full backups are unavailable (rule 1, rule 12).
7. Not tested: real power loss, a truly full disk during a full restore, databases near 8 GiB, real separate mounts, a real Windows start, a real browser against a real back end (section 6, Tests Required).
8. Deleting a replaced protection is permanent. Repeated failed restores that roll back also replace older protections (only the chosen target is excluded), as the preview and last confirmation state before each restore. A permanent delete error leaves the application running but stops new restores with 507 `SYSTEM_RECOVERY_RETAINED_LIMIT` until it is solved: a restart retries the deletion; if it still fails, the system owner checks the log (rule 10).
9. A process killed while a protection is being saved can leave a complete copy of the database in the private `recovery/scratch/protection-*` directory of the system backup root; nothing removes it automatically (rule 10).

#### 4. Validation & Error Matrix

| Input/state | Outcome |
|---|---|
| Anonymous or Agent token / other user | 401 / 403 |
| Unknown or duplicate key, GET/DELETE body other than empty or `{}` | 400 `SYSTEM_RECOVERY_INVALID_INPUT` |
| Body above 64 KiB or query above 4096 bytes | 413 `SYSTEM_RECOVERY_INVALID_INPUT` |
| Wrong backup-era login / too many attempts | 422 `SYSTEM_RECOVERY_PROOF_DENIED` / 429 `SYSTEM_RECOVERY_PROOF_LIMIT` |
| Expired review / mismatched digest or target / stale actor | 409 `SYSTEM_RECOVERY_REVIEW_EXPIRED` / `SYSTEM_RECOVERY_REVIEW_MISMATCH` / `SYSTEM_RECOVERY_STALE_STATE` |
| Insufficient space at peak admission | 500 `SYSTEM_RECOVERY_STORAGE_INVALID`; `数据库所在磁盘`, `备份目录所在磁盘` or `上传或历史文件所在磁盘` (in that priority), available rounded down and required rounded up |
| Damaged current budget / persistently invalid logo metadata | 422 `SYSTEM_RECOVERY_INTEGRITY_FAILED`: `当前数据库的安全预算记录损坏，拒绝恢复` / `无法核对当前业务文件引用，请稍后重试；如果反复出现，请检查正式记录和 Logo 文件是否缺失或损坏` |
| Protection manifest lists the database under `files` or another unknown namespace | 422 `SYSTEM_RECOVERY_INTEGRITY_FAILED` |
| Conflicting operation before maintenance admission closes | 409 `SYSTEM_RECOVERY_BUSY` |
| New preview in audit mode, changed paths or reserved login name | 409 `SYSTEM_RECOVERY_RESTART_REQUIRED` |
| Source from another installation, different app version or different schema; manifest `app_version` is `unavailable`; current version cannot be confirmed | 422 `SYSTEM_RECOVERY_INTEGRITY_FAILED` (installation/schema) or `SYSTEM_RECOVERY_UNSUPPORTED` (app version, including `unavailable`, which never matches) |
| Current application version cannot be confirmed (missing or invalid `frontend/package.json`) | capability reason `version_unknown` (lowest priority); preview/confirm 409 `SYSTEM_RECOVERY_UNAVAILABLE` (`无法确认当前应用版本，暂时不能回档`); protections/records/cancel remain available |
| Unfinished protection deletion, or more than four retained pairs (for example five after an abort) | 507 `SYSTEM_RECOVERY_RETAINED_LIMIT` (capability reason `retained_limit`) |
| Acceptance or start unresolved | 500 `SYSTEM_RECOVERY_OUTCOME_UNKNOWN` |

#### 5. Good / Base / Bad Cases

- Good: preview, confirm, 503 during the switch, sign in with the backup-era account, read `completed`.
- Base: a failure before the fence ends as `aborted_before_switch` with unchanged data and the old logins.
- Bad: resend a confirmation after a lost answer; read a 503 as a result; delete `.crf-recovery-` files to get the service back; restart again and again during a rollback; treat `unavailable` as a matching app version; build SQLite URLs or URIs by string interpolation.

#### 6. Tests Required

- Backend: `test_system_recovery_*.py` (hermetic, synthetic data, real SQLite, both journal modes, killed processes). The API file covers a full restore, a restore back to its protection, repeats, uncertain commits, access and four end-to-end cases: restored Agent tokens refused while a fresh owner issue works, restored logo/original bytes match the backup, a backup-retention round after restore, and exactly the seven declared routes. `test_system_recovery_space.py` covers simulated volumes, shrinking free space, WAL, peak and refusal cases; `test_system_recovery_after_restart.py` covers audit reads, retry and exhaustion; `test_system_recovery_rollback_proof.py` checks the scratch refusal before attempt accounting; `test_system_recovery_startup_paths.py` covers the three startup outcomes, layout/initialization startup paths, no deletion at start-up, partial initialization and transient lock-check errors; `test_system_recovery_switch_window.py` covers the pre-fence budget, the 300 s re-verification limit and the switch window; `test_system_recovery_held_requests.py` covers the 60 s stale-ticket refusal, held connections, queued screenshots and more than 10000 active projects; `test_system_recovery_service_refusals.py` and `test_system_recovery_service_refusals_2.py` cover service, coordinator, router and rollback-proof refusals; `test_system_recovery_foundation_refusals.py` and `test_system_recovery_foundation_refusals_2.py` cover storage, verify, generation, protection and control refusals. `test_system_recovery_pair_removal.py`, `_files.py`, `_api.py`, `_repair.py`, `_durability.py`, `_refusals.py` and `_crash.py` cover the replacement rule: victim order (aborted leftovers first, then oldest by `created_at, rowid`; own pair and target excluded), the victim bound into the contract digest (changed victim returns 409 without a request row), the fifth restore deleting the exact files of that pair while the other pairs, live data and unrelated files stay intact, abort and blocked outcomes, killed-process points, directory flushes and repair at the next normal start, I/O error refusing new restores with 507 until a restart finishes, unsafe path refusals, space shortage with four pairs, and the normal-start call before `init_db()`. `test_system_recovery_app_version_unavailable.py` covers `version_unknown` capability and preview/confirm 409, unaffected protections/cancel, `unavailable` never matching and the backup warning; `test_system_recovery_startup_logging.py` covers the single finished warning after successful recovery and no line on failure; `test_database_path_special_chars.py` covers special-character paths and the startup refusal (§20 rule 10).
- Frontend: `systemRecoveryContract.test.js`, `SystemRecoveryPanel.spec.js`, `SystemRecoveryJourney.spec.js`, `SystemRecoveryMaintenance.spec.js`, `SystemRecoveryStartup.spec.js`, `SystemRecoveryRefresh.spec.js`, `SystemRecoveryVersionUnknown.spec.js`, `LoginViewBehavior.spec.js` (single Enter submission). The panel specs cover the victim time in preview and final confirmation, rejecting a missing `replaced_protection` (and `null` while full), the `retained_limit` text, the removed-protection note in records, and the `version_unknown` text with no restore form.
- Not covered by these tests: real power loss, a truly full disk, actual separate mounts, completing preflight near the 8 GiB database limit within 600 s, a real Windows start, multiple instances, a browser against a real backend, an unauthenticated slow-request attack or Nginx buffering.

#### 7. Wrong vs Correct

```js
// Wrong: treat every failed confirmation as a refusal, or send it again.
// Correct: look up a coded refusal; otherwise preserve uncertainty.
if (isRecoveryRefusal(failure)) await settleRefusal(scope, requestId, refusal);
else settle(scope, requestId, 'unknown');
```

---

## How to Maintain Cross-Stack Contracts

### Before Changing Contract Code

1. **Search both stacks**:

```bash
# Search for the constant/function name
grep -r "WEIGHT_CHINESE" backend/ frontend/
grep -r "SAFE_OFFSET" backend/ frontend/
```

2. **Read both implementations**:

```bash
cat backend/src/services/width_planning.py
cat frontend/src/composables/useCRFRenderer.js
```

3. **Run tests on both sides**:

```bash
cd backend && python -m pytest tests/test_width_planning.py
cd frontend && node --test tests/columnWidthPlanning.test.js
```

### After Changing Contract Code

1. **Update shared fixtures** (if applicable)
2. **Run full test suite on both stacks**
3. **Update this index if contract changes**

---

## Adding New Cross-Stack Contracts

When creating a new cross-stack contract:

1. **Create shared fixture** in `backend/tests/fixtures/`
2. **Document in this index** with:
   - Contract ID
   - Backend file
   - Frontend file
   - Shared constants/functions
   - Synchronization checklist
3. **Add tests** that use shared fixture on both sides

---

## Quick Reference

| Contract | Backend File | Frontend File | Shared Fixture |
|----------|--------------|---------------|----------------|
| Width Planning | `services/width_planning.py` | `useCRFRenderer.js` | `planner_cases.json` |
| Ordering | `services/order_service.py` | `useOrderableList.js` | None |
| Auth Token | `services/auth_service.py` | `App.vue` | None |
| Preview / Export Parity | `services/export_service.py`, `services/width_planning.py`, `services/word_table_parity.py` | `useCRFRenderer.js`, `formFieldPresentation.js`, preview components, `styles/main.css` | Strict comparator JSON + exported `.docx` |
| Form Paper Orientation | `models/form.py`, `schemas/form.py`, `database.py`, `routers/forms.py`, `services/export_service.py` (+ clone/import) | `components/FormDesignerTab.vue`, `components/VisitFormPreviewDialog.vue` (visit preview; `VisitsTab.vue` is the bridge only) | None |
| API Base Path | `main.py` (zero-aware; `/`-relative only) | `vite.config.js` (`VITE_BASE_PATH` → `base`), `composables/useApi.js` (`apiUrl` at fetch boundary), 10 bypass call sites (`App.vue` 3 + `WordImportDialog.vue` 1 + `LoginView.vue` 1 + `ProjectInfoTab.vue` 2 + `OrganizationManagementView.vue` 2 + `DocxScreenshotPanel.vue` 1) | `frontend/tests/basePathDeployment.test.js` |
| OID / Identifier Charset + Uppercase Authoring | `schemas/_common.py`, `schemas/codelist.py`, `routers/fields.py`, `routers/forms.py`, `routers/codelists.py`, `routers/units.py`, `routers/visits.py`, `services/field_profile_service.py` | `composables/oidValidation.js`, `composables/fieldDefinitionAutocomplete.js`, `components/FieldsTab.vue`, `components/FormDesignerTab.vue`, `components/CodelistsTab.vue`, `components/UnitsTab.vue`, `components/VisitsTab.vue` | None |
| Reference Delete Guard | `services/field_definition_reference_service.py`, `routers/codelists.py`, `routers/units.py` (delete guards unchanged) | `composables/referenceDeleteGuard.js`, `CodelistsTab.vue`, `UnitsTab.vue`, `FieldsTab.vue`, `FormDesignerTab.vue`, `styles/main.css` | None (contract test `test_reference_delete_contract.py` + `referenceDeleteGuard.test.js`) |
| Horizontal-Table Edit Guard | `services/inline_table_guard.py`, `services/field_restore_service.py`, `routers/fields.py` | `composables/formFieldPresentation.js`, `components/FormDesignerTab.vue` | `backend/tests/fixtures/inline_table_block_cases.json` |
| Agent Tool Boundary | `agent_dependencies.py`, agent routers/schemas/services, `database_export_service.py`; adapter `agent_bridge/` | `components/AgentAccessDialog.vue`, `composables/useAgentAccess.js`, `App.vue` (settings entry) | Generated manifest + lookup-identity / authoring-contract / real stdio E2E tests (§16); no duplicate fixture |
| Full-System Backup Sets (C7) | `routers/system_backups.py`, `schemas/system_backup.py`, `services/system_backup_*.py`, `config.py`, `background_jobs.py`, `main.py` | `components/SystemBackupsPanel.vue`, `composables/useSystemBackups.js`, `composables/useApi.js`, `components/DesignBaselinesView.vue` | Backend contract tests `test_system_backup_*.py` + frontend `tests/systemBackups.test.js` / `useApiSystemBackupDownload.test.js` / `systemBackupIntegration.test.js` + mounts (§20); no shared fixture |

---

## Common Mistakes

### 1. Updating Only One Side

```python
# WRONG - Only backend updated
WEIGHT_CHINESE = 3  # Changed in backend only
```

```javascript
// Frontend still has old value
const WEIGHT_CHINESE = 2  // MISMATCH!
```

### 2. Not Running Tests on Both Stacks

```bash
# WRONG - Only backend tests
cd backend && python -m pytest

# CORRECT - Both stacks
cd backend && python -m pytest tests/test_width_planning.py
cd frontend && node --test tests/columnWidthPlanning.test.js
```

### 3. Changing Shared Fixture Format Without Updating Tests

```json
// WRONG - Changed fixture format
{ "name": "case1", "input": [...], "expected": [...] }

// Tests still expect old format
const { fields, expectedFractions } = testCase  // FAILS
```

---

## Tests Required

When modifying cross-stack contracts, run:

| Contract | Backend Test | Frontend Test |
|----------|--------------|---------------|
| Width Planning | `tests/test_width_planning.py` | `tests/columnWidthPlanning.test.js` |
| Ordering | `tests/test_order_service.py`, `tests/test_phase0_ordering_contracts.py` | `tests/orderingStructure.test.js` |
| Auth Token | `tests/test_auth.py` | `tests/appSettingsShell.test.js`, `tests/useApiSessionRace.test.js` |
| Preview / Export Parity | `tests/test_export_unified.py`, `tests/test_export_service.py`, `tests/test_width_planning.py`, `tests/test_word_table_parity.py` | `tests/columnWidthPlanning.test.js`, `tests/wordPageGeometry.test.js`, `tests/formFieldPresentation.test.js`, `tests/visitPreviewSplit.test.js`, `tests/component/VisitFormPreviewDialog.spec.js` + strict comparator + manual A4 side-by-side when available |
| Form Paper Orientation | `tests/test_form_paper_orientation.py`, `tests/test_export_paper_orientation.py`, `tests/test_project_copy.py` | `tests/visitPreviewLandscape.test.js`, `tests/wordPageGeometry.test.js` |
| OID / Identifier Charset + Uppercase Authoring | `tests/test_oid_validation.py`, `tests/test_oid_uppercase.py`, `tests/test_copy_name_ladders.py`, `tests/test_field_profile.py` | `tests/oidValidationWiring.test.js`, `tests/oidUppercase.test.js`, `tests/oidEditLengthPolicy.test.js`, `tests/component/OidUppercase.spec.js`, `tests/component/OidEditSave.spec.js` |
| Reference Delete Guard | `tests/test_reference_delete_contract.py`, `tests/test_batch_delete_isolation.py` | `tests/referenceDeleteGuard.test.js`, `tests/referenceDeleteWiring.test.js` |
| Horizontal-Table Edit Guard | `tests/test_inline_table_guard.py`, `tests/test_field_restore.py` | `tests/inlineTableGuard.test.js`, `tests/component/SingleInlineTableGuard.spec.js`, existing designer reorder/history/draft suites |
