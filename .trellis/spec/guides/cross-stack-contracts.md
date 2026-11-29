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
4. The size estimate is not the real SQLite-file delta; UX copy and docs must say so.
5. Frontend policy forms must use the canonical values above; only the user-facing labels may be Chinese (`天/月/年`).
6. The backend tuning constant `ROW_OVERHEAD_BYTES` belongs to the estimate algorithm contract; if it changes materially, docs/tests should be updated together.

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
- **Wire output**: successful tools return closed `{data, project_fingerprint, warnings}` envelopes generated from `AgentToolSuccess[output_model]`. HTTP domain errors are `{detail, code}`; MCP errors are `isError=true` plus `structuredContent: {error: {message, code}}`, not a fake successful output. Agent responses and handled owner success/validation/domain-error responses use `Cache-Control: no-store`; owner framework422 errors redact input values, and429 preserves `Retry-After`. Proposal list/detail `applied` comes from persisted `after_fingerprint`, never the preview command's internal `status="done"`.
- **Bounds before commit**:64KiB JSON input,1MiB complete tool result/adapter response,500 form fields,500 complete reference/option items, search limit1–100 (default20), and50,000 design rows per table and cumulatively for fingerprints. Do not truncate an impact/proposal and then approve/apply it; reject an over-limit complete operation. Output DTO/byte validation occurs before committing a write.
- **Adapter configuration**: required `CRF_AGENT_API_URL` and `CRF_AGENT_TOKEN`; missing/invalid configuration fails before serving tools without printing values. The URL ends in `/api`, contains no embedded credentials/query/fragment, and requires HTTPS except literal `localhost` or a parsed loopback IP; a `127.` DNS prefix is not a loopback check. Fixed same-origin paths, verified TLS, `trust_env=False`, `follow_redirects=False`, bounded streaming responses, no automatic mutation retries. Only a request-ID write/preview timeout triggers at most one fixed POST result lookup with the original tool and arguments; unresolved outcomes keep that identity, while lookup `IDENTITY_REUSED` is a definitive rejection and is re-raised unchanged. Connection failures and HTTP5xx return `BACKEND_UNAVAILABLE` without lookup; retry an uncertain write only with its original identity. Apply timeouts keep the original `change_id`; never regenerate a proposal to guess recovery.
- **Manifest/SDK boundary**: exactly the ten unique allowlisted names with dict input/output schemas; reject missing, malformed, nonlocal or unresolvable schemas before registration. References (`$ref`/`$dynamicRef`/`$recursiveRef`) are restricted to resolvable `#`/`#/...` targets. Use built-in `Draft202012Validator.check_schema` for both schemas, not just validator construction; no remote metaschema fetch. Keep SDK input validation and explicitly validate successful output before returning `CallToolResult` (the pinned SDK's fast path bypasses its usual output-schema check). Sanitize schema/library errors instead of echoing values or tracebacks.
- **Export privacy**: `database_export_service.py::AGENT_PRIVATE_TABLES` is stripped child-before-parent from each exported SQLite **copy**, followed by VACUUM. Existing live-source state is untouched; imports/merges/project copies do not ingest/copy credentials, proposals, results or audit rows. Source rollback alone does not revoke a credential; explicit owner revocation remains an operator action.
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
- `test_agent_access_concurrency.py`: real SQLite read/write ordering and `BEGIN IMMEDIATE` before authorization; concurrent stale or duplicate writes cannot both commit conflicting effects. `test_agent_access_exports.py`: all export forms strip private schema/data and vacuum the copy, live source unchanged, imports/copies do not propagate agent state. `test_agent_authoring_contract.py`: frontend authoring rules and backend registry/normalization agree; maintain existing profile/ordering/inline-guard/isolation regressions.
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
- All three product DB export variants strip the fixed revision triggers from the COPY before dropping `project_design_state`, pruning or VACUUM. Never alter the live source. Explicit graph import/merge/clone ignores source online state/schema and creates fresh target state; external templates remain query-only, migration-free and compatible without this table. Administrator full-system backup/recovery is a separate future boundary, not this stripping helper.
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
- C6 handoff (required future caller, not implemented by RWG): choose exclusive `project_history_removal` admission at the route, never nest it inside an already-held shared archive lease; discard preflight state and reauthorize current admin in a fresh physical IMMEDIATE transaction. Current full-revision/review binding, actual protected pre-state, graph replacement/validation, private proposal treatment and receipt must share that transaction. Preserve the Project row and counter monotonicity; never restore online state from the snapshot. Call `rotate_project_design_identity(session, project_id)` after final validation and before the one commit, even for empty/no-op replacement. The helper atomically mints a fresh incarnation and increments the existing counter exactly once; triggers may additionally increment for graph DML. Rollback restores both graph and online state. Counter-only `invalidate_project_design` is NOT replacement safety. History/status/review bookkeeping calls neither primitive. Return the new complete tag only in the committed C6 receipt; caches/history change only after accepted success. Management-first invalidates an earlier full C6 review; rotation-first rejects old management seeds. The unconditional helper alone is not a review check. C8 DB rewind additionally needs external auth/recovery generation; no system restore is implemented here.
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
# Correct future C6 caller: exclusive admission, current admin/full reviewed tag,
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
- Private online tables: `design_baseline` (completed immutable payload/provenance/layout/hashes/storage identity), `design_baseline_artifact` (two fixed-kind deferred-FK indexes), `design_baseline_capture` (unique project/actor/request binding, input digest, pending/failed/completed/deleted state). `init_db()` installs guards via `initialize_design_baselines`; external/import render contexts never do. `HISTORY_PRIVATE_TABLES` is the product-export stripping inventory.
- Browser routes under `/api/admin/projects/{project_id}/design-baselines`: `GET|POST /`; `GET /capture-context`; `GET /requests/{request_id}`; `GET|DELETE /{baseline_id}`; `GET /{baseline_id}/originals/{kind}`. Project selection uses `GET /api/admin/design-baseline-projects`.
- `POST` closed body: `{request_id: lowerHex32, label: string(1..100), remark?: string(0..2000), column_widths?: object, retry?: strictBoolean}` plus exact `If-Match` from capture-context. `DELETE` closed body: `{confirm_pair_loss: true}` with literal boolean validation, not numeric1/string truthiness. Lists use `limit=20` default/max100 and nonnegative offset (project selector explicitly requests100).
- Frontend: lazy `DesignBaselinesView` in App's admin KeepAlive; `useDesignBaselines(active)` owns each host's state/tickets; `DesignBaselinePreview` delegates to the shared Word preview and pure frozen-graph adapters. `api.getOriginal(url)` uses the existing authenticated GET boundary and returns `{blob, sha256}` without cache. `api.del(url, {data, withResponse:true})` is opt-in JSON deletion; legacy deletion return/request semantics stay unchanged.

#### 3. Contracts

**Archive lease admission:** Run browser/admin preflight authentication under a physical read `BEGIN` before any user SELECT, then discard that snapshot with rollback. Only after acquiring project access/removal protection may a fresh `BEGIN`/`BEGIN IMMEDIATE` establish the current authorization, active-project and history snapshot; release its transaction before releasing protection. Preflight preserves401/403 before disclosing busy state. Never carry its snapshot across lease admission: a deletion committed in the gap must be observed as404, not stale metadata followed by missing-file500; role/auth-version/recycle changes in the gap must also be rechecked. This refines the following coherent-snapshot rule without changing ordinary owner or Agent gates.

1. Within one real short SQLite snapshot, establish `BEGIN`/`BEGIN IMMEDIATE` **before** current browser-JWT/admin/project authorization and revision/graph reads. No owner-helper broadening or nineteenth-writer/Agent wire change. Target must be active and each resource must belong to that exact project. Every read, replay, download and delete repeats current authorization.
2. Canonical schema1 includes explicit design columns from project plus all nine dependent tables, including unplaced libraries and registered legacy `field` rows. Preserve source IDs, case, nulls, order and persisted annotations; no authoring validators, autoflush, repair or runtime account/control rows. Model-column classification drift fails visibly. Nonempty legacy `field` is represented but currently refused for formal rendering, never silently dropped.
3. Freeze actual bitmap bytes with bounded reads/link/file-identity checks, plus explicit independently authored layout matching actual table identities/counts. Design/reference, actual asset, layout and original checksums are distinct. Capture-context pairs its snapshot with `source_revision` in body and `X-CRF-Design-Revision`; the host refuses mismatched envelopes. It cannot flush another browser's drafts/annotations or inherit designer localStorage. Browser-only row heights are not Word inputs.
4. Commit pending identity and release the live writer transaction before real sequential eCRF/aCRF rendering from one frozen input in an internal standard-library subprocess. No app/bootstrap/live config swap or durable queue. Reauthorize current token/admin/active project before completed DB publication; project incarnation must match, but ordinary later design writes do not invalidate frozen originals. Both files must validate before a completed immutable row can exist; original index insertion uses deferred FK before the guarded parent insert.
5. Bind request ID to project, current actor and canonical label/remark/layout/source revision. Identical completed replay returns the same record even after design edits; changed input conflicts. Pending/failed work requires explicit retry; active same-request work refuses overlap. Deleted identities remain tombstoned, never recreate. A lost/unknown commit outcome retains possibly committed files and requires status lookup, not automatic retry or guessed cleanup.
6. Downloads use retained bytes with exact indexed size/SHA-256 and safe fixed filenames; missing/corrupt/shared/linked files fail instead of rendering replacements. All dedicated route successes and handled errors are no-store; no raw paths, request values, tokens or private file identity in public DTOs. Immutable creation timestamps use naive UTC persisted values and explicit `Z` response strings, without changing existing recycle timestamp semantics.
7. Optional `CRF_STORAGE_DESIGN_HISTORY_PATH` (or `storage.design_history_path`) defaults to database-parent/design_history. Keep it private and separate from DB, uploads and public/static assets. Implemented overlap checks cover DB ancestry, uploads, repository frontend/assets/backend uploads and `CRF_STATIC_DIR`; links are refused. Operators must keep it outside transient-resource and future package roots. Opaque server keys, private staging and atomic move precede DB completion. Explicit cleanup pins **every ancestor** from root with non-following directory handles before relative unlink; checking lstat then opening a full path is insufficient. Preserve unknown/shared files and observable post-commit orphans; never sweep manual history. Unsupported safe-unlink platforms retain/warn.
8. Product full/user/project exports strip history/capture/artifact tables and their triggers on the copy before VACUUM; imports/merge/clone never inherit them, source unchanged. Faithful future C7 DB/files sets use a separate inclusion boundary. Recycle retains local history; both final-purge callers hold `reserve_project_history_purge` across DB delete/commit and explicit local cleanup. Active history readers/captures or artifact leases block removal. Logo cleanup still uses its existing helper. Package-owned independent copies are not live-history purge targets.
9. Capability `data_only|formal_pair`, origin `manual|scheduled|restore_protection`, and storage source `live_history|full_set` are independent. `describe_history` only reports originals for an actual complete pair. The current online model/API produces manual/live formal pairs; pure readers support synthetic data-only/full-set contracts for later children, not a claimed C6/C7 producer.
10. Host callbacks require uninterrupted project/lifetime/auth generation; deactivation/logout/session loss/disposal discards late results and follow-up reads/downloads. Confirmed deletion rechecks the original scope after the dialog resolves. Uncertain creation preserves the original request payload/id for explicit status/retry; no implicit revision refresh/review overwrite. Unrelated theme storage events do not discard creation input. Keep the shared `normalFillChars(index, group, scope)` callback shape and full-size paper inside this host's scroll viewport. Mirror current Word form ordering (`NULL` compares as999999, not0) and option NULL-last ordering without rewriting persisted values. Ordinary editor/export workflows remain unchanged.

**Future C6 exclusive admission:** RWG adds an internal rotate+advance primitive, not a restore producer. A C6 replacement route must choose `project_history_removal` exclusion before its authoritative transaction; shared `archive_scope` access alone is insufficient, and removal must not be nested inside an already-held shared lease. Discard preflight state, reauthorize current admin/active project/full reviewed revision after admission, and hold exclusion through the one graph/protection/proposal/receipt/rotation commit. Do not call purge or cleanup merely to obtain exclusion. Existing C2 publication incarnation checks remain defense in depth: a synthetic bypassed-overlap must fail truthfully with `BASELINE_PROJECT_CHANGED`, without a completed row, leaked lease or staged-file-success claim. Full C6 graph replacement and real recovery acceptance remain separate work.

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
- Bad: read the live DB/Logo separately for each file; label incomplete staging as complete; replace missing originals by rendering; reuse an old deleted request; apply product stripping to a faithful C7 backup; unlink through a checked-but-replaced ancestor.

#### 6. Tests Required — Assertion Points

- Backend `test_design_snapshot.py`: closed registry/unplaced/legacy/privacy/hash and real WAL multi-connection coherent race, no autoflush.
- `test_frozen_render.py`: real pair/frozen Logo/actual explicit widths, pre-write/seek/truncate and expanded ZIP limits, both save callbacks, OPC parts/finalizer ownership, Windows-only TOC notice, safe child diagnostics, Windows atomic transport routing/error cleanup for both TOC settings and501 without unsafe fallback when capability is unavailable, recovered protocol streams, private import failure, timeout/busy/partial failure and parent-I/O-error POSIX process-group cleanup (including an already-gone group). Native acceptance additionally covers parent loss immediately after creation/before resume, not only after admission.
- `test_frozen_render_windows.py`: fixed-width Win32 ABI/large handles, job/thread ownership and admission/close failures, borrowed/recovered streams, invalid/nonpipe handle refusal, duplicate/CRT transfer and partial-failure cleanup. Linux fake-kernel tests must not be presented as native missing-stdio/package proofs; actual native pair/byte/deadline and no-console tests remain a separate required gate.
- `test_frozen_render_windows_process.py`: creation-time attributes/fixed-width process ABI, three-handle allowlist/no job inheritance, returned-thread ownership, unsupported/setup failure without fallback, bounded input/output and cleanup, partial/adoption/late pipe errors, first/second Thread.start failure without joining unstarted threads, and exit/wait failures. Actual native pre-resume parent loss and an unchanged console=False package are separate gates with main-owned runtime evidence; statement coverage cannot replace them.
- `test_design_baseline_models.py` / `test_design_baseline_storage.py`: paired deferred parent insert, immutable metadata/index, tombstone binding/no revision change; exact bytes/links/leases, directory **and ancestor** replacement, disk refusal/cleanup failure.
- `test_design_baselines.py`: current admin/Agent/owner/resource checks, physical BEGIN-before-auth, real pair/download, stale/missing revision, replay/conflict/deletion, render-time role/auth/lifecycle changes, commit faults/explicit retry and frozen Logo. Fresh file-backed WAL connections must also cover delete-before-read-admission→404, admission-gap role/auth-version/recycle changes→403/401/404, admitted-read deletion→409 with exact bytes, and unauthorized busy-project requests→401/403 without leaked leases.
- `test_design_baseline_exchange.py` / `test_design_baseline_purge.py`: all product exports strip/VACUUM without source mutation; faithful copy includes; import/merge/clone exclude; recycle retention, both callers commit-before-unlink/rollback/active protection and sealed-copy independence.
- Frontend `designBaselinePreview.test.js` / `useApiOriginals.test.js`, mounted `DesignBaselinesView.spec.js` / `DesignBaselinePreview.spec.js` / `AppDesignBaselines.spec.js`: shared-safe readonly rendering, preserved nullable ordering, independent manual widths and callback signatures, narrow-screen paper scrolling, no designer storage, original checksums/download URL cleanup, no automatic retries, uncertain lookup, explicit whole-pair warning/cancel, late project/session/deactivation/disposal responses and admin-only navigation.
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

---

### 19. Administrator Historical Differences and Word Revision Summary

#### 1. Scope / Trigger

C3 owns same-project captured-design comparison, the administrator comparison UI and an independent Word revision summary. Synchronize this contract when modifying comparison DTOs/readers, matching/order/impact/filter/count semantics, report generation or the archive-host lifecycle. C2 (§18) still owns persistence/originals/leases; C6 owns quick capture/project restore, C7 owns sealed-set production/read authorization, and C8 owns system recovery. No new migration, persistent identity, live-edit/merge/restore API, Agent change or scheduler is introduced here.

#### 2. Signatures

- `design_history_reader.py`: frozen `CapturedDesignRecord(design, info, column_widths_json)`, `make_captured_record(design, *, record_id, label, created_at, kind, origin, storage_source, column_widths=None, asset_hash=None, artifacts=())`; `CapturedRecordReader.read(record_id) -> CapturedDesignRecord`; `compare_history_records(reader, before_id, after_id, *, project_id, form_id=None, category=None)`.
- `design_comparison_service.py`: `compare_design_records(before, after, *, form_id=None, category=None) -> ComparisonResult`; no DB, files, capture, rendering or writes. C6 can pass a validated coherent ephemeral current capture; C7 readers can serve the original captured project after live-project purge without querying live Project existence in the pure layer.
- Dedicated current-admin GET routes under `/api/admin/projects/{project_id}/design-baselines`: `/comparison` and `/comparison/report`, registered before `/{baseline_id}`. Closed query: required `before_id` / `after_id` (lower-hex32), optional `form_id` / `category`, optional `result_hash` (lower-hex64). `/report` requires `result_hash`; both routes reject duplicate/unknown query keys. Category is `semantic|layout|order|delivery`.
- Frontend `DesignBaselineComparison.vue` / `useDesignBaselineComparison({projectId, active, rows, page, contextVersion}, onAccessLost)` owns selection/result/report state; `comparisonGroups(result)` de-duplicates shared details, `formatComparisonValue(value, present)` preserves null/empty/absent. `DesignBaselinesView` synchronously advances `contextVersion` across every project/active departure, even when A→B→A coalesces before child render.
- `design_revision_report_service.py`: `render_revision_report(result) -> bytes`; independent in-memory DOCX text/tables, using existing python-docx and C2's bounded seekable package sink. Response uses fixed safe filename, DOCX media type, SHA-256 in the existing opt-in `X-CRF-Original-SHA256` transport header and `Cache-Control: no-store`. This header does not turn the report into an archived original.

#### 3. Contracts

1. Reuse §18 preflight/fresh protected `archive_scope` admission. GET holds a short physical read snapshot established before current token/admin/project reads and no writer transaction; compare/download repeats authorization per request. `LiveBaselineReader` checks exact project membership, snapshot/layout hashes, complete pair indexes and actual retained-original size/hash through C2's verifier before comparison. It never reads current design/Logo or regenerates originals. Ordinary owner/Agent access stays denied; no product/private exchange inventory changes.
2. Producer validation preserves schema1 IDs/case/nulls/legacy design values, refuses forged content hashes and incomplete/invalid artifact indexes, and derives capabilities from `kind`, not origin. `layout_mode` is `server_automatic|explicit|uncaptured`. Quick inputs have no independent layout/assets/originals; compare common persisted design including orientation/annotations, but label uncaptured files/independent widths unavailable rather than deletion/corruption. Current live API/UI produces/selects only C2 formal pairs. Synthetic data-only/scheduled/full-set readers establish the handoff, not an implemented C6/C7 producer.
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
