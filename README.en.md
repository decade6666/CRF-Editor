# CRF Editor

**English** | [中文](./README.md)

## Introduction

CRF (Case Report Form) Editor is a form design and management tool for clinical research. The system supports creating, editing, and managing various forms in clinical research projects, and can export forms to standard Word document format.

### Key Features

- **Project and Access Management**: Create and manage clinical research projects with account-password login, admin user management, project isolation, and a dedicated admin workspace
- **Visit Management**: Define and manage research visit workflows, support visit sequences and form associations, and maintain visit-form mappings through an in-page visit-flow workspace with matrix / single-visit views
- **Form Designer**: Full-screen visual form designer supporting multiple field types (text, numeric, date, radio, multi-select, single checkbox, etc.), drag sorting (the highlight line marks the insertion boundary — a field lands above the target row; an end-of-list drop zone moves a field to the absolute end), and design notes; date-time / time fields support hour-only formats (date-time `yyyy-MM-dd HH`, time `HH` / `hh AP`)
- **Live Preview & Quick Edit**: Unset numeric decimal precision renders as zero decimal places in previews and Word exports without rewriting stored values; explicit precision remains unchanged. The designer provides a live preview and supports double-clicking previewed fields to quickly edit instance properties such as labels, colors, inline layout, and default values; copying a regular field first creates a local draft that is persisted only after Save, while log-row copies remain immediate because log rows are not field-library definitions; in complete mode, both the designer and the visits form preview can switch between eCRF / aCRF views, the paper title shows the form OID beside the name (hidden when absent), and the aCRF field OID / form-domain annotations support vertical dragging, persisted positions, 75%-translucent backgrounds, and export-matched styling
- **Field Library / Code Lists / Units**: Centralized management of reusable field definitions, option dictionaries, and measurement units; in the field library, single-/multi-choice fields can add or edit the referenced option dictionary inline without switching to the code-list page; when confirming such an inline add/edit while the pending option label input still has content, an "option not added yet" reminder first offers add-and-save or return-to-edit (shared by the field library and the form designer); the inline-edit "impact" confirmation appears only when the dictionary is referenced by two or more forms — multiple references within a single form save directly; a single checkbox is codelist-free, can define checkbox text (defaulting to `✔` when empty), and renders as `field label | □checkbox text` in previews and Word exports
- **List Ordering and Ordinal Quick Edit**: Code lists, options, units, fields, visits, visit-form relations, and the form list in the designer all support drag ordering; double-clicking the ordinal cell opens direct target-position input backed by the existing reorder endpoints
- **Reference-Aware Delete Guard**: Deleting a referenced dictionary, unit, field, or form opens an alert listing the reference locations and refuses the deletion (references must be removed first; dictionaries/units referenced only by library fields not yet placed in any form are blocked as well); batch deletes are grouped in a single dialog — referenced objects are notice-only and never deleted, unreferenced objects are confirmed and deleted, and a mixed batch reports how many were deleted vs kept
- **Basic / Complete Edit Modes**: Hide advanced identifiers such as OIDs and variable names by default, and expose them consistently in complete edit mode; form / field / codelist OIDs are restricted at edit time to letters, digits, `-`, `_`, `.` only — invalid characters are blocked immediately without rewriting existing data; newly authored or manually edited form / field / codelist / unit / visit OIDs are uppercased automatically at entry and on save (ASCII letters only — non-ASCII input is never expanded; legacy, imported, and snapshot-restored identifiers keep their original casing, and unit / visit OIDs gain no new charset restriction; new field-copy OIDs use an uppercase `_COPY` suffix while human-readable names stay unchanged; OIDs remain case-sensitive, so a legacy lowercase OID (e.g. `ae01`) and a newly entered `AE01` are distinct identifiers that are never merged — in the designer, pick the existing field definition from the candidate list to reuse it); codelist option codes are free-form like labels; when the project database type is 赛美斯 (Saimeisi), manually edited field OIDs are capped at 8 characters and form OIDs at 10 characters on save (automatic defaults and untouched existing values are exempt), and the field/form OID inputs enforce the caps at entry time — typing or pasting beyond the limit is blocked (other project types are unrestricted)
- **Import Flows**: Supports template `.db` import, project database import / full-database merge import, and Word `.docx` compare-based import preview with an original-document screenshot evidence panel (deterministic parsing; the "import effect" preview renders the parsed fields as-is); unfinished Word-import uploads and project-database import temp files left by an interrupted process are automatically cleaned up after 24 hours by default; after a successful template import, the workspace immediately shows the first newly imported form (canceling the switch keeps the original form and unsaved draft)
- **Template Field Search**: In complete edit mode, a read-only non-modal draggable "Template Field Search" dialog cross-references all usable template-library fields by OID / label / source-form OID (label-type fields, log rows, and soft-deleted projects are excluded automatically); results rank in four groups (field exact/substring > form-OID exact/substring > field fuzzy > form-OID fuzzy) reusing the shared fuzzy rules, the source column shows inline multi-line "form OID + form name" (name only when the OID is missing, "library only" for library-only definitions); sources are read-only, while clicking a populated cell in any other column copies its content
- **Export Flows**: Supports Word export (eCRF / aCRF) and database export; Word export includes a short-term rate limit and width-adaptive fill lines, pre-rendered table-of-contents entries with real page numbers when LibreOffice is available, and aCRF floating OID / domain annotation boxes that do not disturb eCRF table text (75%-transparent box backgrounds keep the underlying content visible while annotation text and borders stay opaque); preview and export share the same annotation geometry and red visual style, and a strict preview/export table-field parity comparator is included
- **Project Copy and Logo Handling**: Supports deep project copy and runtime logo upload / copy / delete coordination
- **Form Preview**: Preview form field layout directly from the visits management panel, reuse the Word-preview row-height resize experience, and show export-matched persistent annotations in aCRF view; the visits preview and the designer preview now share a fixed A4 page, and aCRF red annotation boxes default to vertical-center alignment within the cell
- **Session Management**: Shows remaining JWT session lifetime in the header, warns near expiry, and supports click-to-refresh
- **Settings and Data**: Regular-user settings are grouped into Account, Interface, and Project & Data cards. The account row holds Change Password and Log Out; Basic / Complete edit mode and Light / Dark theme use segmented selectors with immediately persisted preferences. Current project, Agent authorization, exports (current / all projects), and imports (project file / Word document) stay together, with project-dependent actions disabled when no project is selected. Admins retain global configuration and Close / Save. The dialog supports dark mode, narrow-screen wrapping, and internal scrolling in short windows
- **Global Fuzzy Search and Dark Mode**: Built-in search boxes in all five tabs (Projects, Visits, Forms, Fields, Code Lists), ranking exact matches first and partial matches by matched text length, plus light / dark theme switching
- **Desktop Distribution**: Supports PyInstaller packaging, auto-opening the browser, and running from a system tray icon

## Technical Architecture

### Technology Stack

**Backend**

- **Backend Framework**: FastAPI + Uvicorn
- **Database**: SQLAlchemy ORM + SQLite
- **Data Validation**: Pydantic v2
- **Configuration**: PyYAML
- **Document Export**: python-docx
- **Testing Framework**: pytest + hypothesis

**Frontend**

- **Framework**: Vue 3 + Vite
- **Component Library**: Element Plus
- **Drag Ordering**: vuedraggable + sortablejs
- **Testing Framework**: node:test + a lightweight property-test helper (testProperty.js); vitest + @vue/test-utils + happy-dom component mount tests (`tests/component/`)
- **Optional Runtime**: LibreOffice — required by the Word-import original-document screenshot panel on Linux/macOS, and also used for server-side Word table-of-contents page-number precomputation; missing LibreOffice keeps the screenshot panel unavailable and non-empty fallback page numbers with Word field correction

### Project Structure

```text
CRF-Editor/
├── config.yaml.example      # Config example (all optional params); copy to config.yaml
├── backend/
│   ├── main.py              # FastAPI application entry point
│   ├── app_launcher.py      # PyInstaller desktop entry
│   ├── requirements.txt     # Python runtime dependencies
│   ├── requirements-dev.txt # Python dev / test dependencies
│   ├── src/
│   │   ├── models/          # Data model layer (SQLAlchemy ORM)
│   │   ├── repositories/    # Data access layer
│   │   ├── services/        # Business logic (import / export / ordering / cloning)
│   │   ├── routers/         # API routing layer (auth, projects, visits, forms, fields, etc.)
│   │   ├── schemas/         # Request/response schemas (Pydantic)
│   │   ├── config.py        # Config loading and atomic updates
│   │   └── database.py      # SQLite engine, sessions, and lightweight migrations
│   └── tests/               # pytest / hypothesis tests
├── frontend/
│   ├── src/
│   │   ├── components/      # Vue components
│   │   ├── composables/     # Vue composables
│   │   ├── styles/          # Global styles
│   │   └── App.vue          # Root component
│   ├── tests/               # node:test regression checks + tests/component/ vitest mount tests
│   ├── package.json         # Frontend dependencies and scripts
│   ├── vite.config.js       # Vite configuration
│   └── README.md            # Frontend module guide
└── assets/
    └── logos/
        └── README.md        # Static logo resource notes
```

### AI Collaboration Context

- Root context: `.claude/CLAUDE.md`
- Backend module context: `backend/.claude/CLAUDE.md`
- Frontend module context: `frontend/.claude/CLAUDE.md`
- Structured index: `.claude/index.json`

These documents support AI-assisted development by recording module boundaries, entry points, cross-stack contracts, testing strategy, and deployment security constraints. Update them when features, commands, or test entry points change.

## Installation

### Requirements

- Python 3.10 or higher
- Node.js: building the frontend alone needs `^20.19.0 || >=22.12.0` (required by Vite 7); full frontend development including the vitest 5 component mount tests needs `^22.12.0 || ^24.0.0 || >=26.0.0`
- LibreOffice (required by the Word-import original-document screenshot evidence panel on Linux/macOS, e.g. `sudo apt install libreoffice-writer-nogui` on Ubuntu/Debian; also used for server-side real page numbers in Word table-of-contents entries — without it the screenshot panel is unavailable and exported files keep non-empty fallback page numbers that Word/WPS can correct by updating fields)
- Windows + MS Word (optional, the Windows render backend of the Word-import screenshot evidence panel; requires additionally installing `pywin32` and `docx2pdf`, or LibreOffice can be used instead)

### Installation Steps

1. Clone the repository

```bash
git clone https://github.com/your-username/CRF-Editor.git
cd CRF-Editor
```

2. Create virtual environment

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate
```

3. Install backend dependencies

```bash
pip install -r backend/requirements.txt
```

4. Install frontend dependencies

```bash
cd frontend
npm install
```

5. (Optional) Customize configuration

Copy `config.yaml.example` in the project root to `config.yaml` and adjust as needed (the example lists every optional parameter with its default):

```bash
cp config.yaml.example config.yaml
```

The full set of optional parameters (unset fields fall back to the commented defaults; relative paths resolve against the project root):

```yaml
app:
  title: CRF编辑器                     # App title, default CRF编辑器
database:
  path: ./database/crf_editor.db       # SQLite file path, default ./crf_editor.db
storage:
  upload_path: ./uploads               # Upload directory, default ./uploads
server:
  host: 0.0.0.0                        # Listen address, default 0.0.0.0
  port: 8888                           # Listen port, default 8888
template:
  template_path: ./database/xxx.db     # Template .db path, must stay in allowlist and end with .db, default empty
admin:
  username: admin                      # Reserved admin username, default admin
  bootstrap_password: change-this-before-production  # Reserved admin bootstrap password, default empty
auth:
  secret_key: change-this-dev-only-secret  # JWT secret, dev only; production must use CRF_AUTH_SECRET_KEY
  algorithm: HS256                     # JWT algorithm, default HS256
  access_token_expire_minutes: 60      # Token TTL in minutes, 1-60, default 30
recycle_bin:
  interval_minutes: 60                 # Cleanup polling interval in minutes, 1-1440, default 60
  min_retain_hours: 24                 # Minimum retain window for size cleanup in hours, 0 disables the guard
  age:
    enabled: false                     # Enable age-based cleanup, default false
    value: 30                          # Threshold, >=1, default 30
    unit: day                          # day / month / year; month=30 days, year=365 days
  size:
    enabled: false                     # Enable recycle-bin total estimated-size cleanup, default false
    value: 500                         # Threshold, >=1, default 500
    unit: MB                           # MB / GB; size is estimated, not the real DB-file delta
```

For public deployment, prefer the `CRF_*` environment variables listed in the root `.env.example`, especially:

- `CRF_ENV=production`
- `CRF_AUTH_SECRET_KEY=<long random secret>`
- `CRF_AUTH_ACCESS_TOKEN_EXPIRE_MINUTES=60`
- `CRF_ADMIN_BOOTSTRAP_PASSWORD=<reserved admin bootstrap password for production>`

In production mode, the backend now applies the following default hardening:

- `CRF_AUTH_SECRET_KEY` is mandatory; the YAML secret is no longer a production fallback
- `/docs`, `/redoc`, and `/openapi.json` are disabled
- baseline security headers are added to responses
- login and high-cost import endpoints are protected by a single-node in-memory rate limiter
- project logos reject SVG/XML on upload and block historical unsafe logo reads
- `template_path` must stay inside the allowlisted directories and end with `.db`

### Recycle-Bin Auto Cleanup

The admin workspace recycle bin now supports configurable auto-cleanup policies (disabled by default; stored under the root `config.yaml` `recycle_bin` section):

- **Age rule**: permanently delete recycled projects whose `deleted_at` is older than N days / months / years (`month=30 days`, `year=365 days`; no calendar-month / leap-year math)
- **Size rule**: when the **total estimated size** of all projects in the recycle bin exceeds N MB / GB, permanently delete the oldest-deleted projects one by one until the total falls back under the threshold
- **Minimum retain window**: the size rule can additionally protect recently deleted projects for a configured number of hours; `0` disables this guard
- **Preview before save**: admins can run a dry preview to see which projects would be removed before enabling or saving a policy

Notes:

- The displayed "size" is an estimate derived from the project graph and logo files; it is **not** the true on-disk SQLite file delta
- Auto cleanup performs **irreversible hard deletes**; use the preview and confirmation flow before enabling it
- The cleanup loop is an **in-process single-instance background task**; like the login/import rate limiter, it is not intended for multi-instance deployments sharing one SQLite database

## Usage

### Start the Application

**Option 1: Production Mode** (build frontend first, then start backend)

```bash
# 1. Build frontend
cd frontend
npm run build

# 2. Start backend (serves frontend static files)
cd ../backend
python main.py
```

After starting, open `http://localhost:8888` in your browser to access the web interface.

> To deploy the frontend under a subpath (e.g. `/crf/`, sharing a domain with other sites), build with a subpath base instead: `cd frontend && VITE_BASE_PATH=/crf/ npm run build`, and strip the `/crf/` prefix in the Nginx reverse proxy before forwarding to the backend. Default builds only serve root-path `/assets/...`; desktop packaging must use a default build (see the Option 3 warning).

When `CRF_ENV=production` is set, uvicorn automatically disables hot reload (suitable for long-running processes); for background execution with automatic startup on boot, use the "Production Deployment (Linux / systemd)" section below.

When `CRF_ENV=production` is set:

- `/docs`, `/redoc`, and `/openapi.json` return 404
- the canonical login endpoint is `POST /api/auth/login`
- if no usable reserved admin exists, startup repairs or creates it from `CRF_ADMIN_BOOTSTRAP_PASSWORD`; startup fails fast when that value is missing
- the login endpoint and the database / Word import endpoints can return a unified 429 JSON response: `{"detail":"操作过于频繁，请稍后重试"}`, with `Retry-After`

**Option 2: Development Mode** (hot reload, run frontend and backend separately)

```bash
# Terminal 1: Start backend
cd backend
python main.py

# Terminal 2: Start frontend dev server
cd frontend
npm run dev
```

Access the frontend at `http://localhost:5173`. API requests are automatically proxied to `http://127.0.0.1:8888`.

API documentation is available at `http://localhost:8888/docs` in development mode; it is disabled in production.

**Option 3: Desktop Entry** (for packaged PyInstaller distribution)

```bash
cd backend
python app_launcher.py
```

The desktop entry launches the local backend, opens the browser automatically, and keeps a tray icon running.

> ⚠️ Before packaging, build the frontend with the **default root path** (i.e. `cd frontend && npm run build`, without `VITE_BASE_PATH`). The desktop entry serves static files from `http://127.0.0.1:8888/` directly; a subpath build would make the page request `/crf/assets/...` and render blank.

### Login and Admin Migration Notes

- Authentication now uses the existing `username` + password pair through `POST /api/auth/login`.
- Legacy accounts without a password receive a migration hint in development; production returns a generic unauthorized response.
- After an administrator logs in, the app lands on a dedicated admin workspace and does not render the normal project list or CRF editing shell.
- The admin workspace header offers a "User Management / Organization Management" switch: user management keeps users, batch project operations, recycle bin and cleanup policy; organization management maintains org presets in a full-width table with dialog editing, shows an immediate Logo thumbnail after upload, and supports click-to-zoom preview; both pages share the wide shell and switch without re-fetching data or logos thanks to KeepAlive.
- Administrators use that workspace to set initial passwords for new users and reset passwords for legacy accounts during migration.

### Basic Workflow

1. **Admin bootstrap (first production startup)**: ensure `CRF_ADMIN_BOOTSTRAP_PASSWORD` is configured and audit the reserved admin account immediately after go-live
2. **Create Project**: Create a new clinical research project in the normal project workspace
3. **Define Visits**: Add visit nodes and set visit sequences
4. **Design Forms**: Create CRF forms in the form designer and maintain design notes
5. **Add Fields**: Select from the field library or create new fields; copying a regular field creates a local draft in the designer and persists it only after Save, then configure instance-level display properties
6. **Associate Forms**: Link forms to the corresponding visit nodes and preview layouts plus eCRF / aCRF annotations from the visits page
7. **Import Data**: Run template import, project database import, or Word compare-based import when needed
8. **Export Results**: Export the project as a Word document or database template

### Form Domain (domain)

- In Complete edit mode, the create-form dialog, edit-form dialog and designer's Form Properties pane expose an optional Form Domain input. It holds one free-text value: `dM / Vs` keeps its case and punctuation, is not split into multiple domains, and has no standards lookup or OID validation.
- Domain uses the same explicit save as name, OID and paper orientation. Cancel makes no write; failures preserve input. Inline edits participate in the existing save/discard/stay leave prompts. Switching to Basic mode only hides the input and does not discard unsaved changes.
- An authored clear or whitespace-only change saves as `null`. Nonblank text keeps its case and whitespace; editing another property does not rewrite an existing domain, including legacy empty values or spaces. After saving, designer and visits aCRF previews and aCRF Word use the same stored text, trimming its outer whitespace for display and omitting blank annotations. Ordinary eCRF output is unchanged.

### Multi-page Edit Conflict Protection

- Core form/field create, save, order, delete, saved drafts and undo/redo submit the project state loaded with their editable data. Design notes and aCRF annotation saves, including the visits preview, are protected too. This is stale-write protection, not a project lock or realtime collaboration.
- A conflict preserves the local input/intent for review of base, local and latest values plus current reference impact. Cancel writes nothing. Confirmation targets only the reviewed state; another write requires renewed review. A target missing from the latest state is refused and never silently recreated or redirected. Accepted overwrite history uses the actual replaced state; rejected attempts add no history.
- After another page or an Agent changes the design, this page's old undo/redo is never replayed: the prompt only shows the latest state, and **重新载入设计** (reload design) clears this form's undo history only after a complete reload. **Known limitation:** no persistent object identity was added, so an object deleted and recreated within the same project with the same ID, OID and binding is indistinguishable from the original; ordinary saves rely on the user confirming the latest state shown in the review. Old pages are always refused after a project is deleted and recreated.
- A page's own sequential saves, drags, reorders and undo never treat its own previous save as a conflict (for example saving design notes, then dragging a field or editing form properties). After a drag or reorder overwrite is confirmed in review, the page reloads the latest design. After this page quick-adds a dictionary/unit or copies a whole form, the next protected save continues directly only when complete server before/after state tags (opaque labels identifying a design state) and matching loaded data prove continuity with this page's own writes. External gaps, missing tags from an older server or insufficient proof still require conservative review; a fresh tag is never paired with old input, and a successful add/copy is never automatically repeated.
- While the same project remains open and the login session is unchanged, whole-form copy freshly reloads the form list even if the selected form changes while it is pending. Completion never switches back to the source, reloads current fields, overwrites unsaved input/drafts or clears current undo history. Adoption of source-selection continuity remains selection-bound; refreshing a list cannot authorize stale input. When a normal response supplies the copy id, **复制成功** is shown only if that id is in the actual current list. If newer local work supersedes the list read and the current list does not contain the copy, the message is **表单已复制，但当前列表尚未显示新表单，请刷新后核对，勿重复提交** (copied, but not yet shown; refresh and verify rather than resubmitting). An actual failed list read separately reports **表单已复制，但列表刷新失败，请刷新后核对，勿重复提交**. Leaving and returning to the project, changing login session or closing the designer suppresses the old copy's late list/completion feedback. The copy POST is never automatically repeated; preserve input and verify the result first.
- A successful designer **重新载入** (reload) replaces the entire form list and its state tag together, preserves the selected form and removes externally deleted rows. Editing another form uses its reloaded name/domain, not a stale row under a new tag. Existing unsaved-input confirmation remains; new state is installed and old undo/redo cleared only after a complete read with unchanged input and no superseding local state. Form/field input, editor-identity or draft changes while waiting report **重新载入未应用：读取期间编辑内容已变化，当前输入和撤销记录已保留** (not applied; input and undo retained). New input remains saveable even after explicitly discarding an earlier field edit. Unchanged input is also protected when an accepted local write or newer snapshot overtakes the read, or when reorder, field/draft save, membership mutation or history replay is still busy at installation: **重新载入未应用：读取期间本页有新操作或仍在进行的操作，当前显示和撤销记录已保留** (not applied; newer or pending local work, display and undo retained). A departed project, selection or login context cancels silently. Rejection does not cancel an in-flight write or clear history; later saves retain their loaded baseline, external changes still require separate review, and Cancel preserves local input. This is not a global edit lock or a guarantee that every concurrent refresh is newest.
- After design notes are saved through conflict review, only property panes without unsaved edits are synchronized. Existing drafts and dirty input (unsaved changes), together with their original loaded state, remain intact and require their own review on save. An older notes read cannot undo a newer completed reload. Closing or reopening a quick-dictionary dialog also prevents the original operation's late reads from replacing a newer selection, draft or dialog session.
- After quick-adding a dictionary in the field library or designer, returning to an already-open **选项** (Options) tab locally refreshes its list and retains the current selection if it still exists, without an extra global editor refresh. If creation committed but a required follow-up read fails while the operation is still current, its original add dialog closes with **字典已创建，但列表刷新失败，请刷新后核对，勿重复新增。** (created, but refresh failed; verify rather than add again). A successful read that does not contain the new dictionary has a distinct already-created/not-yet-visible warning and never binds unverified data. A genuine creation-request failure still retains the original dialog and input for correction; successful creation is never automatically retried.
- Discarding an old field edit with **取消** in the unsaved-field prompt, then choosing **保留当前内容** in the reload confirmation, restores the persisted field currently displayed by this page with its original loaded baseline. Abandoned text no longer remains with later input unable to save. This cancellation step itself does not reread the design, write or clear undo history; new input can save normally, with separate conflict review if external state changed. Confirming reload without entering new input still installs the complete latest design and clears old undo history. **Remaining feedback limitation:** overlapping reloads can produce a conservative but redundant content-changed warning; it does not mean an earlier successful reload was not applied.
- Switching form/project or closing the preview still submits a queued drag once against its loaded state; if the design changed meanwhile and the page no longer shows that form, nothing is saved and a message explains why. Drag/order conflicts offer **放弃本次拖动** / **放弃本次排序** (discard this drag/reorder), restoring the saved position or order; other failures keep the existing message and reload the saved state.
- State is project-wide: real dictionary/unit/visit/import/whole-copy writes also invalidate old editor state. Another26 management writers (project profile, visits/relations, dictionaries/options, units and whole-form copy) check project identity—the project/design incarnation loaded with the original data. Ordinary revision changes within that identity do not introduce management-page conflict review, but a replaced identity rejects old commands. Fresh visit/dictionary/unit creation, source-only additive imports and new-project operations are explicitly classified exceptions, not a bypass for arbitrary old row ids. Credentials, approvals and history bookkeeping are not design changes. Product `.db` exports strip online revisions/triggers; imports/copies get fresh state. Existing Agent fingerprint, approval and replay protocols are unchanged.
- Management dialogs/cards, selected source objects, batch confirmations and ordering retain their opening/start data and tag. Refreshing a list never relabels old input; refusal retains input until an explicit reopen/reload of actual fresh data. If the list changes before an opened reorder is submitted, a visible refusal says nothing was saved. An already-committed reorder or option change still refreshes while its original project/login lifetime survives, without reclaiming a later selection or replacing a new draft. A committed-but-unreadable quick-dictionary edit explicitly asks for verification without resubmission rather than calling the save failed. Project Information creates metadata/Logo drafts from one paired detail read; **重新载入资料** explicitly replaces those drafts. An already-committed response that cannot be verified blocks repeat saves until reload. Late saves or Logo reads cannot clear newer input or a newly chosen image. This is prerequisite write protection only: **five-minute snapshots, project restore controls and the complete restore flow are not implemented**. The concurrent-import binding defect is fixed and passes API/synthetic-concurrency regressions; this is not live-browser, complete-restore or production-deployment acceptance.
- Template-library and Word imports remain additive and do not require an old-page state tag. Before reading reusable target unit/dictionary IDs, the server acquires SQLite's database-wide write lock (one writer at a time), preventing bindings to concurrently replaced content. Word parsing stays outside that lock; if the project's effective multiselect policy changes meanwhile, no imported content is added and the user must upload, preview and import again. Template-source reads can lengthen the lock hold; other writes retain the existing 5-second lock-wait timeout and may fail. Five seconds is not an import-duration bound, and production/max-size lock timing is unmeasured.
- **Compatibility:** update backend, frontend and desktop artifacts together, and adapt external callers before rollout. Nineteen core writers compare the full `If-Match`; another 26 management writers validate the complete tag but compare only project identity. Both use `X-CRF-Design-Revision` from the same editable response (also returned on protected 204 responses). Once authorization and resource/member validation pass, missing tags return 428 `PRECONDITION_REQUIRED`; stale/malformed tags return 409 `STALE_STATE`. Invalid management reorder members retain their existing write-free 400 error. There is no accept-missing compatibility switch. Preserve old-page input before reloading; never fetch a current tag and automatically retry. Whole-form copy also sends its original source-list tag, while quick dictionary/unit creation retains before/after tags for continuity proof. Startup upgrades conservatively invalidate old states. Old code does not enforce this protection after rollback; do not roll back one side, drop private state/triggers or reset identities/counters ad hoc.

### One Horizontal Table per Form

- Consecutive fields with the horizontal-table marker enabled form one horizontal table. Ordinary two-column field sections do not count and may appear before or after it.
- Compliant forms allow at most one horizontal table. Marker toggles, drag or Ctrl+↑/↓ ordering, quick edit, type changes and draft edits that would add another table are rejected immediately; only that operation is reverted, preserving earlier unsaved names, colors and other edits.
- Existing multi-table forms are not rewritten: edits may retain or reduce their table count, but never increase it. Undo/redo cannot increase the count again after repair. Template, Word and project imports, whole-form copies and whole-project copies retain their existing behavior.
- Single- and batch-delete undo use `POST /api/forms/{form_id}/fields/restore-batch` to restore fields, order and necessary label definitions together: the entire batch succeeds or nothing is written, preventing partial restoration on failure.

### Administrator Formal Archives

The admin workspace has a **备份与留档 (Backup and Archives)** entry. Select an active project, choose **新建正式留档**, review the persisted server design, enter a separate archive label/remark, then generate and save both originals. An archive is complete only after both eCRF and aCRF Word files are generated and validated. Ordinary editing and Word export are unchanged and do not create history automatically.

- **Frozen content**: project design, visits/links, forms, definitions/instances, dictionaries/options and units, including unplaced library dependencies. Preserve source OID case, nulls and order. Nonempty legacy `field` data that cannot be rendered faithfully is rejected visibly, never silently omitted.
- **Layout and Logo**: server automatic widths by default; optional relative column weights are authored only in this page and applied to both originals. This page does not read designer width caches or another browser's drafts, widths or queued annotations. Its preview shows read-only design structure; saved Word originals are authoritative for headers, pagination and full layout. A changed design requires another explicit preview/review, never automatic overwrite or resubmission. The archive label does not rewrite project CRF version/date.
- **Originals and uncertain results**: downloads return the retained bytes, with design/layout and per-original SHA-256 checksums visible in details. Missing/corrupt originals fail rather than being re-rendered. If generation outcome is uncertain, retain the displayed request ID and query its status first; only an explicit retry reuses that same request. Closing the page does not cancel generation already submitted.
- **Access and retention**: capture, list, read, download, request lookup and whole-pair deletion revalidate the current browser administrator. Admins may archive other-owned projects only through this dedicated boundary, not through ordinary designer permissions. Manual history is never auto-evicted. Recycle retains history; final purge removes local files only after the database commit. Confirmed pair deletion is irreversible and removes comparison/download availability. Failed cleanup retains private files and logs a warning; unknown/shared files are not guessed away.
- **Private storage and backup boundary**: optional `CRF_STORAGE_DESIGN_HISTORY_PATH`, defaulting to `design_history/` beside the configured database. It must not overlap the database, upload or static directories or use linked directories. All product full/user/project `.db` exports strip history, artifact indexes and request state; imports, merges and copies do not inherit them. These exchange files are not disaster recovery. Protect the original runtime database, uploads and entire private archive directory together. Full-system backup, scheduling and restoration are not implemented by this feature. Changing the configured path does not migrate existing originals; arrange controlled maintenance separately.
- **Safety budgets**: 256 KiB request, 100-character label / 2000-character remark, 4096 explicit width entries; 50,000 design rows, 32 MiB canonical JSON, 5 MiB Logo; 64 MiB per DOCX / 128 MiB pair / 256 MiB expanded validation per original; 300 seconds per pair, one admitted pair per application process, at least 1 GiB free before staging. Exceeding a budget rejects the new operation without evicting history. These are safety limits, not measured production-capacity guarantees; single-process/single-instance deployment is still required.

> **Platform capability and TOC page numbers**: Windows formal rendering binds a kill-on-close job during process creation; the interface requires Windows 10 / Server 2016 or later. Missing required APIs or attributes still return `501 / BASELINE_PLATFORM_UNSUPPORTED`, never an uncontained launch fallback. Windows does not run external TOC precomputation: both originals retain nonempty fallback page numbers, updateable Word fields and an explicit update instruction. Native lifetime, paired-original, write-bound and actual no-console package private-entry checks have passed; this is not full desktop GUI, Word/WPS or macOS runtime acceptance. Linux and ordinary Word export remain unchanged.

### Historical Differences and Revision Summaries

In **备份与留档 (Backup and Archives)**, administrators can select two archives of the same project as the comparison **start** and **end**, inspect project/visit/library/form differences, and download a separate Word revision summary. Reversed selection is supported: records are not reordered by creation time, and additions/removals and start/end values follow the selected direction. Comparison and reporting are read-only: they create no history, change no current design, and never rewrite retained eCRF/aCRF originals.

- **Changes and counts**: distinguish additions, removals, attribute edits and relative moves, classified as semantic, layout, order or delivery differences. One insertion does not mark every following row as moved. A shared definition/dictionary/option/unit change is counted once with affected-form references. Form/category filters disclose both full and filtered item counts; form filtering retains project-level and unplaced-library/global differences. UI and Word use the same normalized result and filter scope.
- **Identity caveat**: matching uses snapshot row keys, not proof of continuous identity. Delete/recreate, import and restoration can reuse or remap numeric IDs; equal OIDs do not automatically imply the same object or a rename. Conflicting or similar candidates are marked for manual review.
- **Files and layout**: design checksums, layout provenance and original-file checksums are distinct. Different original bytes alone do not establish a semantic change, and a design checksum is not regulatory proof. Uncaptured data-snapshot files/independent widths are unavailable, not deletions. The current UI selects implemented formal archives only; scheduled quick snapshots and full-system backup producers are still unimplemented.
- **Separate report and safety**: Word summaries bind the displayed pair, direction, filters and result checksum; they are not archived originals. Each comparison/report request revalidates the current administrator and retained-pair integrity. Project/page/session departure suppresses late results and downloads. Complete output is limited to 20,000 differences / 8 MiB JSON, and a separate DOCX to 16 MiB; over-limit operations fail explicitly rather than silently truncating. No restore, merge or original-document redlining controls are added.

Read-only API: `GET /api/admin/projects/{project_id}/design-baselines/comparison`, with required `before_id` / `after_id`, optional `form_id` / `category`. Its `/report` sibling additionally requires the displayed `result_hash` to bind the download to that same normalized comparison.

### Word Document Export Format

The exported Word document contains:

- **Cover Page**: Trial name, version number, protocol number, center number, screening number, etc.
- **Table of Contents**: Pre-rendered entries visible on open with clickable navigation; real page numbers are baked in when exported on a server with LibreOffice, otherwise non-empty fallback numbers are shown and corrected after updating fields in Word
- **Form-Visit Distribution Diagram**: Matrix table showing form-visit associations
- **Form Content**: Detailed form field definitions and controls

## Production Deployment (Linux / systemd)

For long-running Linux servers: the service is managed by systemd — it runs in the background, restarts automatically after crashes, starts automatically on server boot, and all logs go to journald.

> Architecture constraint: the backend uses SQLite (WAL mode) and a single-node in-memory rate limiter, so it **must run as a single process / single instance** and does not support horizontal scaling; do not start multiple instances manually with `python main.py` either, as that causes database write conflicts or port collisions.

### One-time Preparation

```bash
# 1. Build the frontend (the backend serves the frontend/dist static files)
cd frontend
npm ci && npm run build

# 2. Create a virtualenv and install backend dependencies (the script also does this; can be skipped)
cd ..
python3 -m venv backend/.venv-linux
backend/.venv-linux/bin/python -m pip install -r backend/requirements.txt

# 3. Install the document render backend LibreOffice (required by the Word-import screenshot panel; without it the panel is unavailable and TOC page numbers fall back to Word field correction; effective immediately, no service restart needed for screenshots)
sudo apt install -y libreoffice-writer-nogui fonts-noto-cjk   # Ubuntu/Debian; install CJK fonts too when the server has no Windows fonts
```

### One-click Installation

```bash
sudo bash deploy/install-service.sh
```

The first run generates `/etc/crf-editor/crf-editor.env` (filling in a random `CRF_AUTH_SECRET_KEY`) and asks you to edit that file:

```bash
sudo vi /etc/crf-editor/crf-editor.env   # set CRF_ADMIN_BOOTSTRAP_PASSWORD (reserved admin initial password)
sudo bash deploy/install-service.sh      # run again to finish installation
```

The script renders `deploy/crf-editor.service.template` to `/etc/systemd/system/crf-editor.service`, runs `systemctl enable --now`, and prints the service status.

### Manual Installation (without the script)

```bash
# 1. Prepare the env file (must include CRF_ENV=production, CRF_AUTH_SECRET_KEY, CRF_ADMIN_BOOTSTRAP_PASSWORD)
sudo mkdir -p /etc/crf-editor
sudo cp deploy/crf-editor.env.example /etc/crf-editor/crf-editor.env
sudo vi /etc/crf-editor/crf-editor.env

# 2. Render the systemd unit (replace the placeholders with real paths)
APP_DIR="$PWD"
PY="$PWD/backend/.venv-linux/bin/python"
sed -e "s#__APP_DIR__#${APP_DIR}#g" -e "s#__PYTHON_BIN__#${PY}#g" \
    deploy/crf-editor.service.template | sudo tee /etc/systemd/system/crf-editor.service

# 3. Enable and start
sudo systemctl daemon-reload
sudo systemctl enable --now crf-editor
```

### Daily Operations

| Action | Command |
| --- | --- |
| Check status | `systemctl status crf-editor` |
| Follow logs | `journalctl -u crf-editor -f` |
| Restart / stop | `systemctl restart crf-editor` / `systemctl stop crf-editor` |
| Log retention | `sudo journalctl --vacuum-time=30d` |

The service uses `Restart=always`, so crashed processes are pulled back up automatically; logs consume disk space by default, so clean them up periodically as shown above.

### Exposing the Service (choose one)

**Option A: expose the port directly**

Keep `CRF_SERVER_HOST=0.0.0.0` in `/etc/crf-editor/crf-editor.env`, allow `CRF_SERVER_PORT` (default 8888) in the firewall, then access `http://<server-ip>:8888`.

**Option B: Nginx reverse proxy (recommended for public access)**

1. Change `CRF_SERVER_HOST` to `127.0.0.1` so the backend listens on loopback only
2. Configure the reverse proxy following `deploy/nginx/crf-editor.conf.example` (includes large upload `client_max_body_size` and long-request timeouts), run `nginx -t`, then `nginx -s reload`
3. If ports 80/443 are already used by a panel such as 1panel / openresty, add the reverse-proxy site through the panel's website feature instead of placing Nginx config files directly

> Note: whichever option you use, stop any manually started instance (`nohup` / `python main.py`) before enabling the service, or you will hit a port conflict.

**Subpath deployment (shared domain, e.g. `/crf/`)**

When the domain root is occupied by another site and CRF must live under a subpath:

1. Build the frontend with the subpath base (lazy-loaded chunks need the `/crf/` prefix, otherwise they fall through to same-named resources on the root-path site):
   ```bash
   cd frontend && VITE_BASE_PATH=/crf/ npm run build
   ```
2. In Nginx, follow the "Subpath deployment" comment block at the end of `deploy/nginx/crf-editor.conf.example`:
   ```nginx
   location = /crf { return 301 /crf/; }          # redirect the bare path to the trailing slash
   location /crf/ {
       proxy_pass http://127.0.0.1:8888/;         # trailing slash required: strips the /crf/ prefix
       proxy_set_header Host $host;
       proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
       client_max_body_size 100m;
       proxy_read_timeout 600s;
   }
   ```
   All API requests also carry the `/crf/api/...` prefix and reach the backend at `/api/...` after the prefix is stripped — no backend change is needed. Do not also point a root-path `location /` at CRF on the same domain, or resources will cross-talk.

   > Security note: `localStorage` is isolated by origin (scheme + host + port), not by path. Any other site on the same domain root can read CRF's `crf_token` login token. Before subpath deployment, ensure same-domain sites are trusted, or prefer a dedicated subdomain.

### Upgrade Flow

```bash
git pull
cd frontend && npm ci && npm run build   # for subpath deployment: VITE_BASE_PATH=/crf/ npm run build
cd ../backend && <venv-python> -m pip install -r backend/requirements.txt
sudo systemctl restart crf-editor
```

### Backup

State to protect: the original runtime database (normally `database/`, not a UI-exported product exchange file), `uploads/`, the entire private `CRF_STORAGE_DESIGN_HISTORY_PATH` directory (default `database/design_history/`), and `config.yaml` / `/etc/crf-editor/crf-editor.env` (configuration/secrets). Archive indexes and originals must be protected as one state set.

With SQLite WAL, copying `*.db` alone can miss unmerged changes. During an explicitly approved maintenance window, stop the service (`systemctl stop crf-editor`) and protect database/uploads/private archives consistently. `sqlite3 database/crf_editor.db ".backup '/backup/path/crf_editor.db'"` creates a consistent online database copy, but alone does not provide cross-resource database/file consistency and is not full archive disaster recovery. This feature does not implement full-system backup or restoration.

### Uninstall

```bash
sudo bash deploy/install-service.sh uninstall
```

The script only stops and removes the service; it **keeps** `/etc/crf-editor/`, `database/`, `uploads/` and other data and configuration so you can reinstall later.

Security hardening items before go-live (reserved admin bootstrap and audit, secret rotation, multi-instance limits, etc.) are covered in "Deployment Security Notes" below.

## Weekly AI-Assisted Release (GitHub Actions)

The repository ships one release-only GitHub Actions workflow, `.github/workflows/weekly-release.yml`: every Monday at 05:00 China Standard Time (Sunday 21:00 UTC) it checks `main` for unreleased product changes, and when changes qualify, asks a configured external AI to classify the bump (minor feature / patch fix) and draft Chinese release notes, then publishes a version-only commit, a bare three-part tag, a formal GitHub Release, and GitHub-generated source archives. **No Windows/Linux executables are attached, and no production server is deployed.** This is the single workflow exception kept after Actions were removed on 2026-10-08; no merge CI or PR gate is restored.

Detection and publication logic lives in the standalone CLI `backend/scripts/weekly_release.py` (subcommands `plan` / `bump-versions` / `tree-hash` / `publish`), covered by `backend/tests/test_weekly_release.py` (pure logic plus AI/scanner boundaries), `test_weekly_release_git.py` (baseline/transaction/recovery on disposable local Git repos), and `test_weekly_release_workflow.py` (workflow wiring contract).

### One-time operator setup (implementing or merging the code does NOT enable publishing)

Configure in the repository's Settings → Secrets and variables → Actions:

| Name | Stored as | Meaning |
| --- | --- | --- |
| `RELEASE_AI_API_URL` | Variable | HTTPS API **base** URL; include the `/v1` prefix when the gateway requires it; no embedded credentials/query strings, and it must not already end with `/chat/completions` or `/messages` |
| `RELEASE_AI_MODEL` | Variable | Model identifier |
| `RELEASE_AI_API_FORMAT` | Variable | `openai` (default) or `anthropic` protocol |
| `RELEASE_AI_TIMEOUT_SECONDS` | Variable | Optional positive integer, default 60, cap 600 |
| `RELEASE_AI_API_KEY` | Secret (encrypted) | API key, visible only to the AI call step of the planning job |
| `WEEKLY_RELEASE_ENABLED` | Variable | Publication switch; only the exact value `true` allows scheduled or manual publishing |

### Triggers and decision logic

- The schedule runs Sundays at 21:00 UTC (Mondays at 05:00 China Standard Time); GitHub schedules are best-effort and may be delayed. When `WEEKLY_RELEASE_ENABLED` is not `true`, scheduled runs skip before any AI configuration or secret is read.
- Manual runs (Actions → weekly-release → Run workflow) default to `dry_run=true`: planning and validation only, with no remote writes. **A dry run may still send the bounded diff to the external AI once product changes are confirmed — it is not an offline check.** Real publishing requires `dry_run=false` plus the enable flag.
- The comparison is made against the source tree of the last successfully published stable Release (drafts/prereleases excluded), not the last seven days or an arbitrary latest tag: docs-only, test-only, task-record-only, or release-engineering-only changes trigger neither a release nor an AI call; manifests ignore only their three application version fields, so dependency changes still qualify; fully reverted changes do not release merely because commits exist.
- The AI receives commit subjects, file statistics, and filtered, secret-scanned, size-capped text diffs (4 KiB per file, 128 KiB total diff, 256 KiB total request). `.env` instances, real configuration, databases, uploads, screenshots, binaries, and author information are never sent; configuration examples are summarized only, and omitted/truncated files are explicitly marked. The AI must answer with a fixed JSON schema (violations are rejected); the version number is computed locally with integer three-part arithmetic (`0.4.9 → 0.4.10`; minor resets the patch to zero), so the AI can never choose a version.
- When the AI reports insufficient context (`sufficient_context=false`) or a breaking change (`breaking_change=true`), publication stops for manual review. There is no silent patch fallback, and a failed AI request is never presented as a passed review.

### Failure and recovery

- Any test, build, AI, or scanner failure: no remote writes at all.
- If `main` and the tag push succeed but Release creation fails: the run stays in a "pending release" state (tag and version commit exist remotely). The next run validates the same release envelope and finishes that Release without re-bumping or asking the AI again; commits added to `main` meanwhile are not folded into that version.
- Conflicting tags, multiple pending versions, manually created version tags, or manifest-version drift versus the published release always stop for human reconciliation. The automation never force-pushes, never changes branch protection, and never deletes tags or Releases.

### Emergency stop and caveats

1. Set `WEEKLY_RELEASE_ENABLED` to `false` or disable the workflow (prevents new runs);
2. Cancel **all running and queued** release runs from the Actions page and verify they have actually stopped;
3. Inspect remote `main` / tags / Releases to determine whether publication completed or is left pending.

Note that changing the flag alone neither cancels in-flight work nor reverts published content; cancellation can race an in-flight API request. Any deletion or rollback is a separate high-risk operation requiring explicit confirmation.

- Ordinary Variables are not masked; if the API endpoint itself carries confidential information, use a Secret-based scheme instead of putting credentials in the URL.
- Public-repository scheduled workflows may be disabled by GitHub after 60 days without repository activity; forks do not run schedules by default. Re-enable manually or trigger a manual run when that happens.
- This workflow never deploys the production server; production upgrades follow the "Production Deployment" chapter.

## Deployment Security Notes

- On the first production startup, or whenever the reserved admin account is unusable, the app creates or repairs that account from `CRF_ADMIN_BOOTSTRAP_PASSWORD`; provide that value only in a controlled environment and rotate/reset it immediately after takeover.
- After go-live, audit the reserved admin account immediately and confirm that access to it remains constrained to controlled conditions.
- Rotate the historical repository `auth.secret_key` before deployment, and inject the new secret only through `CRF_AUTH_SECRET_KEY`.
- If you move to multi-instance deployment, replace the current single-node in-memory rate limiter with a shared-store limiter.

## Controlled MCP Editing Tools (Agent Access)

Project owners can hand ten controlled editing tools to AI agents through the standard MCP (Model Context Protocol):

- Read-only tools: `crf_list_projects` / `crf_get_project_outline` / `crf_get_form_detail` / `crf_search_field_definitions` / `crf_get_reference_impact`
- Write tools: `crf_add_form_field` / `crf_update_form_field_instance` / `crf_reorder_form_fields` / `crf_preview_shared_definition_change` / `crf_apply_shared_definition_change`

**Credential issuance (owner action)**: as a regular user with a project selected, open the top-bar 「设置」 (Settings) dialog, click 「Agent 授权」 on the 「当前项目」 (current project) row, and issue an agent credential in the 「Agent 访问」 (Agent Access) window that opens (read / read-write, 1–168 hour validity, at most 20 active per project). The entry is disabled while no project is selected and is not offered in the administrator's settings; closing Settings, switching or deleting the project, logging out, or session expiry closes the 「Agent 访问」 window and clears any one-time token. The token is shown once at issuance and can be copied; credentials can be soft-revoked at any time. Agent credentials (with the `crfag_` prefix) and browser login tokens are mutually exclusive, and a credential only reaches the project it was issued for.

**Write-safety mechanisms**:

- Local write tools (add / instance patch / reorder / shared preview) carry an idempotent `request_id` identity: the same `request_id` with the same arguments only replays the existing outcome and never writes twice; the same `request_id` with different arguments → 409 `IDENTITY_REUSED` (a new `request_id` is required). After a response timeout the adapter performs at most one fixed lookup: `POST /api/agent/operations/{request_id}` carrying the original tool name and arguments — a hit returns the original result envelope; `IDENTITY_REUSED` means this call did not run (use a new `request_id`); `UNKNOWN_OUTCOME` (no result) is not proof of failure — retry with the same `request_id`. The shared-change apply keeps the server's `change_id` as its idempotent identity — on an unknown timeout retry the same tool with the same `change_id`, never a new proposal. The adapter never switches to a new identity on its own.
- Writes verify `expected_project_fingerprint` (a canonical project-content fingerprint); a concurrent browser-side edit invalidates the fingerprint and the write is rejected (409).
- Shared field-definition changes follow preview → owner approval → apply: proposals expire after 10 minutes, approval binds the displayed content digest, and a proposal auto-invalidates once the field is edited again on the browser side; a credential can only apply proposals it created itself. The owner list/detail show an execution status derived from persisted apply evidence (not executed / executed) — an internally completed command is never misreported as applied.
- The 「Agent 访问」 (Agent Access) window width is bounded by the viewport (860px desktop maximum, never overflowing narrow screens); long digests/impact content wrap or scroll within their own regions.
- After an agent edits through MCP, an already-open web workbench does not refresh automatically (no push or polling) — click the top-bar 「刷新数据」 button.

**stdio adapter**: `agent_bridge/` ships an official MCP SDK stdio adapter (closed tool allowlist, startup-time tool schema format and local-reference validation, 1 MiB response bound, HTTPS enforced, no automatic retries); setup and client wiring are documented in `agent_bridge/README.md`.

**Credential and audit isolation**: the three agent tables (credentials, operations, audit) are server-private state — they never enter any exported database copy (stripped and VACUUMed at export time) and are not inherited by project copy / import / merge.

## Testing

### Backend
```bash
cd backend
python -m pytest
```

The backend test session is hermetic: database, upload, screenshot, and Word-import temp paths are all redirected to a system temp directory and cleaned up automatically. Config sources are isolated too: the test process never reads the repo-root `config.yaml` and never inherits `CRF_*` config-override variables from the developer shell (except the three conftest forces), so a fresh checkout needs no `config.yaml` or pre-seeded database to run the full backend suite.

Coverage (statistics only, no gate):
```bash
cd backend
python -m pytest --cov=src --cov=main --cov-report=term-missing:skip-covered
```

### Frontend
```bash
cd frontend
npm test                    # node --test tests/*.test.js && vitest run (either failure fails the script)
npm run test:component      # run only the vitest component mount tests
node --test tests/*.test.js # run only the node:test source-level suite
```

The two suites are disjoint and can run independently:
- `tests/*.test.js`: `node --test` source-level regression checks (flat in the `tests/` root)
- `tests/component/**/*.spec.js`: vitest + @vue/test-utils + happy-dom component mount tests (real component rendering with interaction assertions, sharing the `tests/component/setup.js` global registration and mock conventions; includes a Vue-warning gate — any Vue warning during a test, including during unmount, fails that test, implemented in `tests/component/vueWarnGate.js`)

Component tests also cover login, admin user/project/recycle-bin and organization management, codelist/field/unit list editing, and designer form management and field quick edit. They drive real component clicks and inputs while mocking external boundaries such as APIs, confirmation dialogs, and sorting; they do not replace real-browser or backend authorization checks.

Component tests also use `tests/component/testClock.js` to prevent host wall-clock rollback from making Vue discard synthetic clicks. Only backward movement of real `Date.now` within tests is clamped; explicit fake-timer tests retain control of time, and application runtime and runner configuration are unchanged. Regression cases live in `tests/component/testClock.spec.js`.

In the current repository:
- `backend/tests/` holds the backend pytest suite (`test_*.py` modules plus `conftest.py` and `helpers.py`), including some `hypothesis` property tests; `test_weekly_release.py` / `test_weekly_release_git.py` / `test_weekly_release_workflow.py` cover the weekly release's net-change detection, AI config and payload boundaries, secret-scan gates, atomic Git publication transactions, the pending-release state machine, and the workflow wiring contract
- `frontend/tests/` holds the frontend tests: the flat `tests/` root of node:test `.test.js` source-level regression checks (including `testProperty.js`), plus the vitest component-mount test files under `tests/component/` (`.spec.js` files with the shared `setup.js` and `vueWarnGate.js`), covering source-level contracts including designer / visits aCRF annotation geometry, persistence, drag wiring, the post-split parent/child wiring and the mount behavior of the two new designer components (`DesignerWordPreview` / `DesignerAcrfAnnotation`), the visits-preview split parent/child wiring and `VisitFormPreviewDialog` mount behavior (including the integration regression over the full flow → list → preview path), the Word import wizard and the designer ready bridge, field-instance copy, the checkbox field type, OID charset validation wiring, Units/Visits right-side property cards, admin org dialog editing, and the `useApi` session-token race guard
- Strict preview/export table-field parity can be checked with `backend/scripts/compare_word_table_parity.py` against browser preview JSON and the exported `.docx`

### Pre-commit Gate

The repository ships a versioned `.githooks/pre-commit` hook that runs four checks automatically before every `git commit` (target: a few seconds; no test suites or builds):

1. gitleaks staged-secret scan (rules and allowlist live in the repo-root `.gitleaks.toml`; if gitleaks or that config file is missing, the hook fails and blocks the commit);
2. `git diff --cached --check` for whitespace errors and conflict markers;
3. `python3 -m py_compile` syntax check on each staged `.py` file;
4. `ruff format --check` on staged `.py` files when `ruff` is available on PATH (skipped with a one-line notice when absent; enabled automatically once installed).

Enable it (once per development machine):

```bash
git config core.hooksPath .githooks
```

Notes:

- The setting is stored in `.git/config` and is **shared by all worktrees** of this repository — enabling it in one worktree routes commits in every other worktree through the hook as well.
- gitleaks must be installed first: download the single binary for your platform from the [gitleaks GitHub releases](https://github.com/gitleaks/gitleaks/releases) and place it at `~/.local/bin/gitleaks` (make sure `~/.local/bin` is on PATH).
- `git commit --no-verify` can bypass the hook in an emergency, but must not be used routinely; for gitleaks false positives, follow the allowlist process in `.gitleaks.toml`.

### Backend Code Formatting (ruff format)

The backend uses the [ruff](https://docs.astral.sh/ruff/) formatter to keep code style uniform (format only; no lint rules are enabled):

- The version is pinned in `backend/requirements-dev.txt` (`ruff==0.16.10`); configuration lives in `backend/ruff.toml` (line length 120, double quotes).
- Format and check:

```bash
cd backend && python -m ruff format .          # format
cd backend && python -m ruff format --check .  # check only (exit code 1 = files need formatting; other non-zero = runtime/config error)
```

- On 2026-10-09 a single format-only commit (no semantic changes) unified every Python file under `backend/` (134 files, 17 of which also had legacy CRCRLF line endings normalized); that commit is registered in the repo-root `.git-blame-ignore-revs`, and after running the command below `git blame` skips it automatically, keeping line-level history readable:

```bash
git config blame.ignoreRevsFile .git-blame-ignore-revs
```

- The pre-commit hook's 4th check requires `ruff` on PATH: it is skipped with a one-line notice when absent and enabled automatically once installed; "would be reformatted" (exit code 1) and runtime errors (any other non-zero) are reported separately.

## Contributing

1. Fork the repository
2. Create feature branch (`git checkout -b feature/AmazingFeature`)
3. Commit changes (`git commit -m 'feat: add some feature'`)
4. Push to branch (`git push origin feature/AmazingFeature`)
5. Create Pull Request

## License

This project is licensed under the PolyForm Strict License 1.0.0 for non-commercial use only. See LICENSE file for details.

## Contact

For questions or suggestions, please submit an Issue or Pull Request.
