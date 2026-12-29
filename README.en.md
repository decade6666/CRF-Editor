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
- **Export Flows**: Supports Word export (eCRF / aCRF) and database export; Word export includes a short-term rate limit and width-adaptive fill lines, Word-native automatic numbering for form titles (reordering forms needs no manual renumbering), pre-rendered table-of-contents entries with real page numbers when LibreOffice is available, and aCRF floating OID / domain annotation boxes that do not disturb eCRF table text (75%-transparent box backgrounds keep the underlying content visible while annotation text and borders stay opaque); preview and export share the same annotation geometry and red visual style, and a strict preview/export table-field parity comparator is included
- **Project Copy and Logo Handling**: Supports deep project copy and runtime logo upload / copy / delete coordination
- **Administrator Archives, History and Repair**: the admin workspace's **备份与留档** (Backup and Archives) creates formal archives with paired eCRF / aCRF originals, shows quick records that the server checks every 5 minutes and captures only when the design changed, compares any two history records, and restores a project's design to a quick record after a preview and a second confirmation (a protection snapshot is saved first; see *Quick Design History and Project Repair*). The same page adds a separate **系统完整备份（全局）** (global full system backup) panel: it saves the whole application database and managed files and generates fresh frozen originals for every active project, with a daily/manual policy and scheduled cleanup; a **系统回档（全局）** panel on the same page can also return the whole system to a full backup or to a pre-restore protection (see *Full System Backup* and *System Restore*)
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
- State is project-wide: real dictionary/unit/visit/import/whole-copy writes also invalidate old editor state. Another26 management writers (project profile, visits/relations, dictionaries/options, units and whole-form copy) check project identity—the project/design incarnation loaded with the original data. Ordinary revision changes within that identity do not introduce management-page conflict review, but a replaced identity rejects old commands. Fresh visit/dictionary/unit creation, source-only additive imports and new-project operations are explicitly classified exceptions, not a bypass for arbitrary old row ids. Credentials, approvals and history bookkeeping are not design changes. Product `.db` exports never carry online revisions/triggers; imports/copies get fresh state. Existing Agent fingerprint, approval and replay protocols are unchanged.
- Management dialogs/cards, selected source objects, batch confirmations and ordering retain their opening/start data and tag. Refreshing a list never relabels old input; refusal retains input until an explicit reopen/reload of actual fresh data. If the list changes before an opened reorder is submitted, a visible refusal says nothing was saved. An already-committed reorder or option change still refreshes while its original project/login lifetime survives, without reclaiming a later selection or replacing a new draft. A committed-but-unreadable quick-dictionary edit explicitly asks for verification without resubmission rather than calling the save failed. Project Information creates metadata/Logo drafts from one paired detail read; **重新载入资料** explicitly replaces those drafts. An already-committed response that cannot be verified blocks repeat saves until reload. Late saves or Logo reads cannot clear newer input or a newly chosen image. These protections are also a prerequisite for project repair: after an administrator restores a project, a designer or management page that still holds its pre-restore state has edits to existing content refused through the protected endpoints above, with input kept. Fresh visit/dictionary/unit creation, additive imports and project-level operations such as project deletion, copy and ordering are exempt from this identity check; those targeting the current project may still act directly on the restored project (see *Quick Design History and Project Repair* below). The concurrent-import binding defect is fixed and passes API/synthetic-concurrency regressions; neither these automated regressions nor one real-browser walk on a throwaway database is production-deployment acceptance.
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
- **Private storage and backup boundary**: optional `CRF_STORAGE_DESIGN_HISTORY_PATH`, defaulting to `design_history/` beside the configured database. It must not overlap the database, upload or static directories or use linked directories. All product full/user/project `.db` exports copy only product data and never include history, artifact indexes or request state; imports, merges and copies do not inherit them. SQLite statistics tables left by a manual ANALYZE (`sqlite_stat1/3/4`) neither block an export nor enter the exported file. Known limitations: if the database contains other structures this version cannot copy safely (for example virtual tables), all three exports are refused with an error; a table whose generated column forces SQLite's fallback copy makes the export fail with a generic server error; the path form for a database on a Windows network share (`\\server\share`) is corrected but not yet verified on a real Windows host. These exchange files are not disaster recovery. Formal archives and quick history do not provide system restore by themselves; protecting them still requires protecting the original runtime database, uploads and entire private archive directory together, or using the full system backup described below (a separate private root, outside the product exchange files). Changing the configured path does not migrate existing originals; arrange controlled maintenance separately.
- **Safety budgets**: 256 KiB formal-archive request (64 KiB for the quick-history policy PUT), 100-character label / 2000-character remark, 4096 explicit width entries; 50,000 design rows, 32 MiB canonical JSON, 5 MiB Logo; 64 MiB per DOCX / 128 MiB pair / 256 MiB expanded validation per original; 300 seconds per pair, one admitted pair per application process, at least 1 GiB free before staging. Exceeding a budget rejects the new operation without evicting history. These are safety limits, not measured production-capacity guarantees; single-process/single-instance deployment is still required.

> **Platform capability and TOC page numbers**: Windows formal rendering binds a kill-on-close job during process creation; the interface requires Windows 10 / Server 2016 or later. Missing required APIs or attributes still return `501 / BASELINE_PLATFORM_UNSUPPORTED`, never an uncontained launch fallback. Windows does not run external TOC precomputation: both originals retain nonempty fallback page numbers, updateable Word fields and an explicit update instruction. Native lifetime, paired-original, write-bound and actual no-console package private-entry checks have passed; this is not full desktop GUI, Word/WPS or macOS runtime acceptance. Linux and ordinary Word export remain unchanged.

### Quick Design History and Project Repair

Besides formal archives, administrators can use **备份与留档** (Backup and Archives) to view **quick records** captured automatically by the server (the UI also calls them quick history or data snapshots: design data only, without Word originals, Logo, attachments or independent column widths) and, after a preview and a second confirmation, restore a project's design to one quick record. Ordinary users and Agents cannot view, configure, compare, delete or restore this history; administrators can handle other-owned or unowned active projects but gain no ordinary designer permission from this.

- **View and compare**: **历史记录** (History) shows the totals of both kinds, listing formal archives first and then quick records by descending capture sequence; this is not an interleaved timeline, and list position does not prove integrity. Quick rows show the scheduled or restore-protection origin, capture sequence and stored/expanded size, and offer **查看设计** (view design), **删除记录** (delete record) and **预览恢复** (preview restore). Details use a read-only automatic-width preview and show the restorable-design checksum (excluding the project's list position and file references such as the Logo), with no download of nonexistent originals. Formal creation, original downloads and whole-pair deletion are unchanged. Any two records (formal archives or quick records) can be the comparison start and end; when either side is a quick record, only design data is compared and no Word revision summary is offered, and comparison-page hints that mention 留档 (archive) also apply to quick records (see *Historical Differences and Revision Summaries*). Compressed and expanded JSON remain limited to 32 MiB each; product `.db` exchange never includes private history; recycling retains history, and only final project purge cascades it. Reads create no snapshots and policy saves start no extra worker; quick lists may be empty while background jobs are disabled.
- **Internal usage ledger (H1, not independently deployable)**: the online database adds a private global ledger and per-project totals for scheduled/protection snapshot stored bytes and counts. Initial startup backfills metadata only, without decoding history or deleting records. Snapshot mutations and counter deltas commit or roll back together; final purge of one project keeps the global singleton. A later startup refuses missing/inconsistent installed state, versions, guards or totals instead of silently zeroing or rebuilding them; preserve the data and investigate rather than manually dropping tables. Product `.db` export/import/merge/project copy never carries this ledger, whereas faithful SQLite images retain it. **H1 only counts usage: both budgets start NULL, but that does not yet pause existing capture or restore.** Budget settings, admission and UI belong to H2; do not deploy this intermediate slice alone or treat it as capacity/production-performance acceptance.
- **Automatic quick history (background job, on by default after upgrade)**: one round runs at startup, then every 300 seconds from the startup instant; an overrunning round skips the missed slots, without catch-up or overlap. Each round checks every project in ID pages of 100: a changed design gets a new scheduled snapshot, an unchanged one only records the check, recycled and unowned projects only record the skip; scheduled snapshots beyond the retention rules are then cleaned, while restore-protection records are never cleaned automatically. A failing project is logged and the round moves on. The policy is read straight from the config file each round, bypassing the shared config cache, so a save applies from the next round; a config file that exists but cannot be read or parsed ends that round as `failed_internal` with no capture or cleanup, while a missing or empty file means the default policy, as at startup. The round outcome goes to the status API's `round` (`completed` / `stopped` / `failed_internal`; `completed` only when no stop request arrived before the round ended; written once best-effort, never retried; `disabled` stays reserved) and may be left by an earlier process. `automatic_capture_available` and `automatic_cleanup_available` only say whether this process's loop is still running; take freshness from `round.checked_at`. `automatic_cleanup_available=true` with `exclusion_reason=disabled` means the retention rules are off. `CRF_DISABLE_BACKGROUND_JOBS=1` turns off every background job, including recycle-bin cleanup, and both flags then read `false`. Browser sign-in or sign-out does not affect the job.
- **Stopping, performance and capacity notes**: a graceful shutdown (for example one SIGINT from systemd) first signals stop and releases resources only after the in-flight phase finishes; a forced exit (Ctrl+C twice) also waits only for the current phase. One synthetic measurement (WSL, a design close to 32 MiB, not production acceptance): about 3.8 s to drain, about 10 s when two 5-second database lock waits stack up, both within the service template's `TimeoutStopSec=30`; an unchanged round took about 1.8 s and a capturing round about 4.5 s, with the event loop stalling for at most about 0.1 s. The desktop tray's **Quit** ends the process immediately without draining and relies only on SQLite transaction atomicity. Project leases and the concurrency slot are process-local, so multiple instances repeat the work — the same single-node limitation as recycle-bin cleanup. Under the default policy each project keeps about 2016 scheduled snapshots (7 days × every 5 minutes; each process start adds an extra round and snapshots under an active review pin are kept until the pin ends, so this is not a hard cap) of up to 32 MiB each; a continuously changing project can accumulate several GB in a week. A project whose quick history exceeds 256 MiB or 5,000 rows cannot be permanently deleted directly; clean it up in batches first (see *Permanent-deletion limit and quick-history cleanup* below). Each capture or restore requires at least 1 GiB plus twice that operation's compressed snapshot stored bytes of free space on the database volume, and all projects share the disk: any project owner who keeps editing a large design can push free space below an operation's required floor, after which that new capture or restore is refused. Below 1 GiB free, new captures and restores are blocked for every project; checks of unchanged projects do not depend on this floor. Deleting quick history or tightening the policy frees space only inside the database file, not on disk; grow the disk, or compact the database during a stopped maintenance window (SQLite `VACUUM` may need free space of up to about twice the database size). Each round also fully decodes the latest scheduled snapshot of every checked project to confirm it is usable, so rounds lengthen with many projects or large designs, and meanwhile an administrator's restore preview or apply waits up to 10 seconds and goes ahead of the next project to be checked; only if the wait runs out does it report busy (`409 / BASELINE_BUSY`, not executed) and need a later retry. At most 4 requests wait at once; further ones are refused immediately. Automatic capture and new restores stay paused until the global safety budgets are configured; disk capacity still needs your own assessment before going live.
- **Read-only history endpoints**: `GET /api/admin/projects/{project_id}/design-history` (composed list), its `/{record_id}` detail and `/comparison` (formal/quick pairs in either direction, without a report); `GET /api/admin/quick-history/status` and `/policy` return runtime metadata and file-only policy. Lists default to 20, maximum 100; ordinary users and Agents are denied. An absent persisted round returns `recorded=false` and a null status, never invented disabled/success state; `automatic_capture_available` reflects only whether this process's loop is running. Project/round `recorded` indicates only persisted bookkeeping-row presence; a project row may contain sequence highwater alone. Inspect each nullable capture/cleanup/round code for an actual outcome, never display row presence as a completed job. Defaults are seven-day age retention, size retention off and a fixed 300-second interval, executed by the automatic job described above. Integer bounds protect exact browser representation, not storage capacity. Before upgrading, check any existing `config.yaml` `design_history` section: older versions ignored that key, whereas unrelated content, misspellings or unknown fields now fail startup instead of silently falling back to defaults.
- **Safety budgets (H2, global, not independently deployable)**: the expanded **自动快照状态（全局）** (automatic snapshot status, global) card now contains a **安全预算（全局，字节）** (safety budgets, global, bytes) card where the current browser administrator reads and explicitly saves two budgets: scheduled-snapshot budget and protection-snapshot (including restore pre-state protection) budget, both strict positive integers from 1 to 9,007,199,254,740,991. Empty (NULL) means **unconfigured**, never "unlimited". While unconfigured or while accounting is unavailable, new automatic scheduled captures, automatic retention and new restores pause (a committed restore replay still returns its original receipt); rounds still run and record the pause without treating it as a successful capture or a failure, while damaged accounting is a real internal failure counted as a round failure. Once configured: a scheduled insertion requires scheduled usage + this payload ≤ scheduled budget and free space ≥ 1 GiB + 2×payload + 2×unused protection budget; a protection insertion requires protection usage + actual pre-state protection bytes ≤ protection budget and free space ≥ 1 GiB + 2×actual bytes. Equality passes and one byte short refuses; the exact check and the insert share one database writer. When a valid configured quota/reserve pause holds back a changed project, it still runs the existing age/size retention once under the existing bounded rules (latest scheduled snapshot, pins, protection rows, lifecycle and the 500-row / 64 MiB caps preserved), without selecting by this payload, retrying now or advancing the checked revision. A configured restore preview stays advisory (exhausted protection does not refuse the preview); the actual restore enforces exact protection bytes in its final writer. The cleanup preview shows a suspension with zero permitted plans and the project's current real byte total while unconfigured/unavailable, reading and deleting nothing. The API is `GET/PUT /api/admin/quick-history/safety`: GET is read-only and returns the closed view (accounting state, configured flag, both budgets with usage/count/headroom, capture and restore admission, last-observed pause summary); PUT requires both strict positive integers and an explicit boolean confirmation, capped at 64 KiB, accepting no reset, unconfigure, force flag or other fields. If either submitted budget is below current server usage without explicit confirmation it returns `409 / QUICK_SAFETY_CONFIRMATION_REQUIRED` and writes nothing; a save is one fresh database writer (reauthorize admin, compare usage, update, commit), and any post-submit exception returns `500 / QUICK_SAFETY_SAVE_UNCONFIRMED` requiring a re-read, never an automatic retry; a busy writer returns `409 / QUICK_SAFETY_BUSY`. New restore preview/apply return `409 / QUICK_SAFETY_UNCONFIGURED` or `409 / QUICK_SAFETY_ACCOUNTING_UNAVAILABLE` while unconfigured/unavailable, and `409 / QUICK_SAFETY_PROTECTION_LIMIT` when the protection bytes overflow the budget — all definite write-free refusals. The budgets live in the server database, **not in `config.yaml`**, and are separate from the YAML retention policy. They default to empty; that is exactly why new capture/automatic retention/new restore currently pause by default, and H2 is not deployable alone — the remaining C6 gates still apply.
- **Cleanup preview (read-only)**: with a project selected, click **读取清理预估** (read cleanup preview) under **清理预估（当前项目）** (cleanup preview, current project); the result also shows the retention policy it used. Reading deletes nothing; the background job cleans up with the data and policy current at that time, which may differ from the preview. The underlying `GET /api/admin/projects/{project_id}/quick-history/cleanup-preview` calculates the full proposed count/stored bytes and the next bounded batch (up to 500 rows / 64 MiB) under the current file policy. It deletes nothing, accepts no policy override and returns no executable ID list. `projected_cleanup_status` predicts the outcome after a successful next batch with no intervening changes, never an already-completed cleanup; `full_plan`, `next_batch` and unmet limits stay distinct. Current admins only; recycled projects remain 404 and their retained capacity appears in global status, while unowned projects retain everything. With enabled rules and an eligible project, only the highest-sequence scheduled payload is verified; an unusable anchor suspends the plan without falling back. A verified latest scheduled anchor is exempt from age-unmet but still charged to size quota; protection records are never automatic candidates. Active pins (temporarily protected restore sources) match the existing database guard and conservatively retain for less than one extra second, never expiring early. This API passes no performance/capacity gate.
- **Policy save**: expand **自动快照状态（全局）** (automatic snapshot status, global), then under **保留策略（所有项目共用）** (retention policy, shared by all projects) use **编辑策略** (edit policy) and **保存策略** (save policy). Defaults: the age rule is on (7 days) and the size rule is off; size counts only each project's scheduled-snapshot stored bytes (not expanded size), and tightening a rule asks for a second confirmation. When the save result is unconfirmed (any 5xx or lost connection), the page never resends; it re-reads the server policy once for verification. The underlying `PUT /api/admin/quick-history/policy` requires a current browser administrator and all four leaves: `age.enabled`, `age.days`, `size.enabled`, `size.bytes`. Interval, paths, retries and arbitrary config are rejected. The body cap is 64 KiB. Body parsing may reject before authentication: JSON syntax errors return 422; invalid encoding or an integer literal beyond the runtime parser digit limit returns a fixed-detail 400. Rule validation follows authentication. The response contains only both rules and read-only `interval_seconds=300`. Under the existing process-local config mutex, merge raw YAML, validate the complete effective config, then replace from a temporary file; environment-only secrets are never serialized. Existing recycle-bin/template save behavior is unchanged. Saving itself creates no snapshot, deletes no data and starts no extra worker; a running automatic loop applies the new policy from its next round.
- **Publication limits**: parse/validation or write failures before replacement preserve the original file and cache. Invalid server config returns `500 / QUICK_POLICY_CONFIG_INVALID`; save failure returns `500 / QUICK_POLICY_SAVE_FAILED`, without paths/values. After any 5xx or transport loss, explicitly GET and verify instead of automatically retrying. Same-process saves serialize with last writer winning; database authorization and file replacement are not atomic, so later revocation does not cancel an admitted save. Replacement loses YAML comments; synthetic POSIX tests verify a new 0600 file, replacement of a symlink entry without modifying its target, and separation of hard links. These are not native Windows permission/link acceptance. Existing single-process deployment only, not protection from external edits or a power-loss durability guarantee. A rare shared-cache stale-insertion race remains for admin policy reads; the automatic job reads the file directly each round and is not affected. This describes the API and page behavior, not an actual live configuration operation or deployment.
- **Explicit single quick-history deletion**: a quick row's **删除记录** (delete record) first asks for confirmation, naming the project and the permanent loss; each confirmation sends exactly one DELETE and then refreshes the list, and an uncertain result is never resent automatically. The underlying `DELETE /api/admin/projects/{project_id}/quick-history/{snapshot_id}` requires exactly `{"confirm_history_loss":true}`; numeric `1`, strings and extra fields are not confirmation. No query parameters; retain the existing DELETE 256 KiB body cap. Current admins may delete scheduled/protection records of other-owned or unowned active projects, including corrupt records; this route does not serve recycled projects; use **清理快速历史** (clean up quick history) in the recycle bin for those. This permanently loses that data snapshot, not formal archives/current design, and neither generates nor cleans Word/Logo/attachments. An active review pin refuses `409 / BASELINE_BUSY`; missing, foreign and formal-only IDs share `404 / QUICK_SNAPSHOT_NOT_FOUND`. Success returns `deleted`, `id`, `capture_seq`, `origin`, `stored_bytes`; sequence highwater and committed restore receipts survive, while expired/consumed reviews may cascade with their payload.
- **Permanent-deletion limit and quick-history cleanup**: when a recycled project's quick history exceeds 256 MiB, or its snapshots, reviews and restore receipts together exceed 5,000 rows, a manual **彻底删除** (delete permanently) answers `409 / PURGE_HISTORY_LIMIT` and automatic cleanup skips it, continues with other projects and never deletes another project in its place; the recycle-bin list and the cleanup preview show the reason. **清理快速历史** (clean up quick history) shows the total snapshot count, size and how many are pre-restore protections; after one confirmation the snapshots are deleted in batches of at most 500 rows and 64 MiB, can be stopped at any time, and stop once the project is under the limit. The deletion cannot be undone; formal archives, Word originals, Logo and restore receipts stay, the project remains in the recycle bin and permanent deletion needs its own confirmation. An uncertain result is never resent; only a re-read is offered. If the restore receipts alone exceed the row limit, cleanup cannot help. The routes are `GET /api/admin/recycled-projects/{project_id}/quick-history` and `POST .../quick-history/cleanup`, current administrators only. The limit counts quick history only, not formal archives, Agent records or the size of the form design. Synthetic measurement on this host (3,000 fields, 10 formal archives, 4,000 Agent records, 6 samples at each limit): the write lock was held for at most 0.81 s and another writer waited at most 0.88 s; this does not carry over to other hardware.
- **Deletion outcome and capacity limits**: other database/commit errors return `500 / QUICK_SNAPSHOT_DELETE_FAILED`; database admission lock failures may still follow the existing generic 500 path. Every 5xx or transport loss requires explicit list/detail verification, never an assumption that the row remains or an automatic repeat DELETE. Deletion does not guarantee immediate SQLite file shrinkage. The recycle-bin estimate/cleanup algorithm is unchanged and **excludes C6 quick/protection snapshots, reviews, receipts and status**; quick-history APIs account for stored bytes separately. This is not an actual live-history operation.
- **Project repair: preview**: **预览恢复** (preview restore) on a quick row creates one review valid for 10 minutes; the preview itself changes no project design. It lists the restore target (capture sequence, origin and design checksum), the per-category changes (**保留（编号不变）** kept with the same ID, **按快照新建** recreated from the snapshot, **改号重建** recreated under a new ID, **删除** deleted), the current → restored differences, the number of Agent shared-definition proposals that will be retired, and what is not restored: the project's position in the project list, the Logo and uploaded files, the project owner and lifecycle state (such as being in the recycle bin), and browser-local layout and drafts. The online edit revision only moves forward: a restore produces a new design revision. If the restored project name equals another unrecycled project's name, a warning is shown, but nothing is renamed automatically. Only quick records (scheduled or restore-protection) can be restore sources, never formal archives; a preview with more than 20,000 differences plus rebound entries, or more than 8 MiB for the entire preview JSON, is refused, never truncated. If the project has more than 5000 proposals to be retired by the restore (unexpired ones included), the preview is refused and **作废过期提案** (retire expired proposals) is offered: each confirmation retires at most 5000 proposals that expired at least 2 hours ago (or have no expiry), after which you preview again; the page never does this automatically. If more than 5000 remain and have not been expired for 2 hours, restore is still blocked: wait until they have been expired for 2 hours, then retire them. The project owner can also reject proposals in Agent Access if they are still pending, unexpired and the project content has not changed since they were generated.
- **Project repair: second confirmation and apply**: while the review is valid, **确认恢复…** (confirm restore…) opens a confirmation step listing all design data to be replaced and the 10 basic project fields (项目名称, 版本号, 数据库类型, 试验名称, CRF版本, CRF版本日期, 方案编号, 筛选号格式, 申办方, 数据管理单位: name, version, database type, trial name, CRF version, CRF version date, protocol number, screening-number format, sponsor, data-management organization), the **恢复前保护** (pre-restore protection) snapshot saved first, what stays unchanged, browser-local layout and drafts and the proposal impact; it also reminds you that other open pages must reload and that restore runs no retention cleanup. Focus starts on **返回审阅** (back to review), so Enter does not confirm by accident. **确认恢复** (confirm restore) sends exactly one request. The protection snapshot, design replacement, proposal retirement and restore receipt are committed in one database transaction; any failing step rolls everything back, deletes no file or history record, and neither generates nor rewrites Word, Logo or attachments. An expired or unusable review, or a design or proposal set that changed after the preview, is refused and needs a new preview; there is no forced restore. The database volume must have at least 1 GiB plus twice the protection snapshot's size free, otherwise `507 / RESTORE_STORAGE_FULL` is returned and nothing is written.
- **Agent proposals and operation records**: a restore permanently retires every pending or approved-but-unapplied shared-definition proposal of the project (including unexpired ones), and the same content reappearing later does not revive them; applied results and request replays are unchanged. If a field definition deleted by the restore is referenced by this project's Agent operation records, only that reference is cleared; the record, its status and its result are kept.
- **Outcome and receipts**: on success the dialog shows the protection snapshot's sequence, the resulting revision, the resulting design checksum and the request ID, and refreshes the history list, the project list and the receipts. **恢复回执（当前项目）** (restore receipts, current project) lists every administrator's restores of the project, newest first, with **查看目标记录** (view target record) or **查看保护快照** (view protection snapshot) when that record is on the current history page. A pre-restore protection snapshot is itself a valid restore source and can undo a restore. Any 5xx, lost connection or unrecognized response counts as **恢复结果未确认** (outcome unconfirmed): the dialog locks, queries the outcome once automatically and then offers **查询恢复结果** (query outcome); a found receipt means the restore completed; `BASELINE_BUSY` means a restore is still waiting or running, so the outcome stays unconfirmed and can be queried again later; `RESTORE_REQUEST_NOT_FOUND` only means this request had not committed when the lookup ran (a request the server has not yet admitted may still commit later); the **恢复回执** (restore receipts) list is the final record. The page never resubmits a restore automatically.
- **Old pages after a restore**: a restore replaces the project's online design identity. A designer opened before the restore has its saves, undo and redo refused with 「原项目已被替换或无法验证项目身份，不能覆盖或重放旧命令；当前输入已保留，请重新载入设计」 (the project was replaced or its identity cannot be verified; old commands cannot overwrite or replay; input kept, reload the design), with no override confirmation or undo replay (if the restore deleted or renumbered the original object, the message may differ, but the write is still refused). Saves on management pages such as project information are refused too, with input kept (「项目可能已恢复或替换，未保存本次修改；请先保留输入，再重新载入最新内容」: the project may have been restored or replaced; nothing was saved; keep your input, then reload the latest content). Fresh visit/dictionary/unit creation and additive imports do not check project identity and can still write into the restored project. After a reload, saving works normally. Other browsers' undo histories are not cleared centrally; their old commands simply can no longer run. The admin page that performed the restore clears its caches only after confirming its own success.
- **What the design checksums mean**: **设计校验值** (design checksum) in quick-record details, the restore target and the receipt list is that snapshot's content checksum (details also show **可恢复设计校验值**, a restorable-design checksum excluding the project's list position and file references). **恢复后的设计校验值** (resulting design checksum) in the preview and the design checksum in the success summary are result checksums computed under the restore-rules version. Their inputs or rules differ: do not compare snapshot-content, restorable-content and restore-result checksums with each other to decide success; differing values after a correct restore do not indicate an error.
- **Restore endpoints** (current administrators only; a missing or recycled project returns 404): `POST /api/admin/projects/{project_id}/quick-history/{snapshot_id}/restore-preview` (body `{}`; returns the review ID and a token shown only once, and the server stores only the token hash); `POST /api/admin/projects/{project_id}/quick-history/proposal-retirement` (body `{}`; retires expired proposals); `POST /api/admin/projects/{project_id}/quick-history/{snapshot_id}/restore` (body `{review_id, token, request_id}`); `GET /api/admin/projects/{project_id}/quick-history/restores` (receipt list, `limit` 1–100, default 20, `before` for paging) and `.../quick-history/restores/{request_id}` (looks up only the current administrator's own request). All three POST bodies are closed structures capped at 64 KiB; external callers must not retry a restore automatically either.
- **Acceptance scope and limits**: covered by isolated unit, API, real-SQLite concurrency and fault-injection and component-mount tests, plus one real-browser walk with a throwaway database and throwaway accounts (two restore round trips, an old designer and project-information page refusing writes with input kept, and normal saves after reload). This is not acceptance of production, multi-instance deployment, other browsers, screen readers or mobile layouts. Single-process, single-instance operation is still required. For backing up and restoring the whole system see *Full System Backup* and *System Restore* below.

### Historical Differences and Revision Summaries

In **备份与留档 (Backup and Archives)**, administrators can select two records of the same project (formal archives or quick records) as the comparison **start** and **end**, inspect project/visit/library/form differences, and, when both sides are formal archives, download a separate Word revision summary. Reversed selection is supported: records are not reordered by creation time, and additions/removals and start/end values follow the selected direction. Comparison and reporting are read-only: they create no history, change no current design, and never rewrite retained eCRF/aCRF originals.

- **Changes and counts**: distinguish additions, removals, attribute edits and relative moves, classified as semantic, layout, order or delivery differences. One insertion does not mark every following row as moved. A shared definition/dictionary/option/unit change is counted once with affected-form references. Form/category filters disclose both full and filtered item counts; form filtering retains project-level and unplaced-library/global differences. UI and Word use the same normalized result and filter scope.
- **Identity caveat**: matching uses snapshot row keys, not proof of continuous identity. Delete/recreate, import and restoration can reuse or remap numeric IDs; equal OIDs do not automatically imply the same object or a rename. Conflicting or similar candidates are marked for manual review.
- **Files and layout**: design checksums, layout provenance and original-file checksums are distinct. Different original bytes alone do not establish a semantic change, and a design checksum is not regulatory proof. Uncaptured data-snapshot files/independent widths are marked unavailable, not deletions; a comparison with a quick record on either side compares design data only, and the page labels that side. Whole-system restoration (including uploaded files) is described under *System Restore*; full-system backup sets and their in-set comparison are described in the next section.
- **Separate report and safety**: Word summaries bind the displayed pair, direction, filters and result checksum; they are not archived originals. Each comparison/report request revalidates the current administrator and retained-pair integrity. Project/page/session departure suppresses late results and downloads. Complete output is limited to 20,000 differences / 8 MiB JSON, and a separate DOCX to 16 MiB; over-limit operations fail explicitly rather than silently truncating. Comparison itself performs no restore, merge or original-document redlining; project repair runs only from a quick record's restore dialog after a second confirmation, and it rewrites no original either.

Read-only API: `GET /api/admin/projects/{project_id}/design-baselines/comparison`, with required `before_id` / `after_id`, optional `form_id` / `category`. Its `/report` sibling additionally requires the displayed `result_hash` to bind the download to that same normalized comparison. Comparisons that include a quick record use `GET /api/admin/projects/{project_id}/design-history/comparison` (no report).

### Full System Backup

The **备份与留档 (Backup and Archives)** admin page gains an independent **系统完整备份（全局）** (global full system backup) panel alongside project formal archives and quick history, independent of the selected active project. It saves the entire application runtime state (the complete application database, including all users, permissions, Agent credentials/operations/audit, projects and recycle bin, online revision state, C6 quick history/safety budget and formal archive metadata), managed project/organization Logos and existing formal original files, and generates one new frozen formal snapshot plus paired eCRF / aCRF originals for every active project (including unowned projects). It is **not** a product exchange file: the product full / user / project `.db` exports and imports, merges and clones still contain only product data and exclude private history, Agent tables and backup/control data; full-system backup retains those private parts and excludes only source/program/temp files, configuration and environment secrets, template targets, import/screenshot temporary directories and the backup's own output.

- **Private root and isolation**: `CRF_STORAGE_SYSTEM_BACKUP_PATH` (`storage.system_backup_path`) sets the private root; when empty it defaults to `system_backups/` beside the database (ignored by `.gitignore`). It must not contain the database file or overlap the configured `upload_path`, `design_history_path`, the repository `frontend/`, `assets/`, `backend/uploads/` (including screenshot/Word-import temp), `backend/src/` and `agent_bridge/` trees or `CRF_STATIC_DIR` when set (template-library targets are never captured, and the current root check does not compare template paths separately), and refuses links, non-directory entries, other owners or overly permissive modes; symlinked ancestors and group/world-writable non-sticky ancestors are refused (a shared sticky ancestor is allowed only with a trusted immediate child). The fixed layout is `control.sqlite3` (WAL mode, `synchronous=FULL`), `staging/`, `sets/<set_id>/` and `downloads/<transport_id>/`; system restore also uses `recovery/` under the root (plans, protection manifests, receipts and scratch); no raw physical path is stored and no directory is exposed over HTTP. The boundary trusts the service UID / root and filesystem content; it does not defend against concurrent namespace/content tampering by the same UID or root, and it makes no inode-binding crawl or universal power-cut guarantee for SQLite.
- **Policy, scheduling and retention (external control store)**: policy lives in the backup control database (not a new YAML branch; it does not affect C6 quick history YAML policy/H2 budget), defaulting to `schedule.enabled=true`, time `02:00` (server OS local time, **not** UTC), `age.enabled=true`, `days=30`; `size.enabled=false`, `bytes=null` by default (a disabled size rule may keep a configured positive byte value, but an enabled size rule with `null`/non-positive bytes is rejected with 400, never defaulted). The scheduler checks every 60 seconds with a 300-second startup grace; due identity is the server OS-local calendar date, at most the latest missed date is caught up, no historical capture timestamp is fabricated; each due date gets at most 3 attempts with 30 / 120 minute backoff, and attempts never overlap; after a forward clock error is corrected, automatic scheduling holds conservatively with a clock warning while manual backups remain possible. Policy save and cleanup/delete are preview-then-explicit-confirm: policy save binds `expected_generation` (fresh installs start at 0 and increment on save), preview ID, preview hash and current administrator; an unknown response is verified by reading again, never automatically resent. Policy-impact and cleanup/delete previews expire after 10 minutes and are capped at 256 KiB / 1000 rows; over-limit returns 413 `SYSTEM_BACKUP_PREVIEW_LIMIT` without truncation. Cleanup/delete rechecks current policy/catalog generation, current administrator, latest-good protection point, pins and active reads/runs.
- **Automatic cleanup and protection**: only scheduled full sets are automatically eligible; manual backups are never auto-evicted but an administrator can explicitly preview and confirm their deletion. Defaults (30 days by age or optional exact-byte cap) trigger oldest eligible groups first; the latest **verified usable** set, manually/protection-origin groups (automatic path), pins (readers/downloads/runs), active operation sources, and unknown-format or corrupt sets are always protected. Corrupt/unknown sets are reported with warnings (e.g. `SYSTEM_BACKUP_INTEGRITY_FAILED`) and never deleted, never treated as latest-good; when no safe protection point can be proved, cleanup deletes nothing and emits `SYSTEM_BACKUP_NO_SAFE_POINT`. It never pre-deletes old backups to make a new capture fit and never changes the C6 quick-history usage ledger.
- **Current administrator and API**: all routes live under `/api/admin/system-backups` (policy/status, manual run and by-request lookup, paginated sets/projects/records, originals, comparison/report, full ZIP download, cleanup and explicit delete preview/confirm). Every success and error carries `Cache-Control: no-store`; each operation reauthorizes the **current** browser administrator (ordinary owner 403, Agent token 401), never extending Agent or project-owner access. Query/body keys are strictly closed; unknown or duplicate keys return fixed 400 `SYSTEM_BACKUP_INVALID_INPUT` (not generic 422), while request-body/query-string overflow returns 413 `SYSTEM_BACKUP_REQUEST_LIMIT`. Comparison selectors and result hashes require full lowercase hexadecimal syntax; controlled filter refusals retain 422 and comparison/report budget refusals retain 413 with fixed safe details, rather than becoming generic 500 errors. A manual request accepts only `{request_id, confirmed:true}`; an exact replay of the same closed actor/request/input returns the same run without queueing again, a changed input conflicts (409); when background jobs are disabled (`CRF_DISABLE_BACKGROUND_JOBS=1`) or the host is unavailable, manual requests return 409 `SYSTEM_BACKUP_UNAVAILABLE` and never start a detached backup. Scheduled runs record explicit system provenance and never impersonate a real admin account; manual runs record the current administrator identity and auth_version, never a token. App shutdown requests stop first and drains/terminates the running job; non-terminal runs become interrupted after restart and manual work is never automatically replayed.
- **Sets, reading and originals**: each full set is a self-contained directory (recovery database `database/main.sqlite3`, canonical `manifest.json`, original/Logo members, `records/projects.json` name index, record sidecars). The reader verifies manifest/hashes/member boundaries first, then pages projects from captured package data (including recycled projects and names with no record, preserving captured casing, whitespace and free text; real project incarnation is 32 lowercase hex characters), records, details (read-only snapshot and explicit captured column widths) and originals. It reads sealed copies only, executes no SQL from the captured database, never queries current live projects or re-renders from current design/Logo, so sealed sets stay browsable/downloadable after live projects, Logos or history files are purged. A legacy set without the name index returns `SYSTEM_BACKUP_UNSUPPORTED` explicitly only for project name listing, never fabricating names; other record/original reads remain compatible. Switching sets or projects clears both comparison IDs. After editing either ID, compare again. Even if you switch back, an earlier response cannot restore the old result or trigger a pending report download. Reports follow the displayed comparison direction and require its `result_hash`; a mismatch returns 409 `SYSTEM_BACKUP_RESULT_CHANGED`. Originals use the existing exact `X-CRF-Original-SHA256` header and 64 MiB cap; generated in-set comparison reports are capped at 16 MiB.
- **Full-set download and frontend**: `GET /api/admin/system-backups/sets/{set_id}/download` spools the pinned verified set into a private `downloads/` temp with standard-library ZIP (STORE, no extra compression) and streams it with `Content-Length` and fixed filename, creating no second retained set; insufficient space or over-limit returns 507 `SYSTEM_BACKUP_STORAGE_FULL`, and the owned temp is cleaned. The frontend uses `useApi.downloadSystemBackup(url, writable, {signal, onProgress})` to write bounded chunks to a user-selected browser writable sink and is enabled only when `showSaveFilePicker` is available; unsupported capability is reported explicitly, with no whole-file Blob fallback, unauthenticated links or tokens in URLs; type/length/cap mismatch, write failure, cancellation or session rotation aborts source and sink. Existing JSON/64 MiB original methods stay unchanged. Real file-picker and browser walk-through remain C5 follow-up acceptance.
- **Outcome and failure feedback**: choose the matching row's **选择集合** first, then view its projects or download it; unselected or detail-loading rows cannot act on another set. Publishing or failed runs remain visible even before a set enters the catalog. Cleanup/delete previews show warnings; incomplete, no-op, protected or residual outcomes do not claim successful deletion, and unknown outcomes are never automatically retried. Residual storage includes known unreclaimed files and is visibly marked as a known lower bound when measurement is incomplete. Manifests reject pipes, links and other nonregular files before opening; streamed ZIP64 supports members over 2 GiB within the existing safety ceilings, not a production-scale acceptance claim.
- **Finite safety limits (not capacity/latency guarantees)**: removal wait 2 seconds (timeout reports cleanup incomplete); DB/managed-file capture phase 600 seconds; whole run 6 hours; per-pair wait for the existing render slot up to 330 seconds with the 300-second pair render cap; captured database up to 8 GiB; total immutable set up to 16 GiB of content bytes (transport adds 128 MiB header overhead); at most 100000 final set files (including the database, captured/generated originals, Logos, record sidecars, name index and manifest itself), 100000 normalized formal records and 10000 active projects; the exact canonical UTF-8 manifest is capped at 16 MiB, with file count, formal-record count and manifest bytes checked before sealed publication; write body up to 256 KiB (policy PUT 64 KiB); query string 4096 bytes; catalog pages up to 100 items (default 20). When the target volume shares the database device, require 1 GiB free floor + 2× unused C6 protection headroom + expected immediate output; unknown device identity or broken/missing C6 safety accounting fails closed (507/controlled error), never treated as zero reserve. Over-limit checks fail the whole run, never silently dropping projects/files or raising limits.
- **Restore and scope**: full backups only create, read and retain backup sets; see *System Restore* below for restoring one. `latest_good` / manual protection only protect sets from mistaken deletion, not restore verification. When the installation directory lacks or cannot read `frontend/package.json`, a full backup still completes and records the version as `unavailable`, the log carries one warning, and that backup cannot be restored in the application. Single-process, single-instance deployment remains required; multiple instances, external file edits or unmanaged removals are not covered. Verified scope is unit/API/real-SQLite/fault-injection/component-mount plus this task's synthetic integration tests (real synthetic engine, verified reader, FastAPI routes and retention flow with synthetic DOCX/PNG bytes); native Word/WPS outside Windows-contained/LibreOffice, real browser/file picker, production scale, actual power cuts and native cross-platform runs are not verified.

### System Restore

In the **系统回档（全局）** panel on the **备份与留档** (Backup and Archives) page, an administrator returns the whole system to a full backup or pre-restore protection; for one project, use *Quick Design History and Project Repair*.

**Requirements**

- **Runtime**: Linux, production mode (`CRF_ENV=production`), one process and one instance; the database, upload, history and backup directories on ext4, xfs or btrfs.
- **Directories**: every directory from `/` down to them is owned by root or the account that runs the service, not writable by group or others (sticky directories such as `/tmp` excepted) and not a symbolic link. If this is not met, only restore is unavailable and everything else keeps working; once restore has been successfully initialized on a supported installation, a later change to such a layout blocks the whole application at the next start. Exception: a path through a symlink that cannot be resolved blocks the whole application even if restore was never used (see *Startup results* below). A common case is the service running as root (the default in the deployment template) while the program directory is inside an ordinary user's home directory; to change it, plan a new location or service account with the person responsible for the server. Full backups have the same requirement for the backup directory path (see *Full System Backup*).
- **Version**: a backup can be restored only from this installation with exactly the same application version and database structure. After an upgrade, full backups and pre-restore protections made before it cannot be used for restore; full backups stay readable and downloadable, and pre-restore protections are still listed but cannot be restored. Take a new full backup after each upgrade.
- **Version file**: if the installation directory lacks `frontend/package.json` or its content is invalid, the panel says the current application version cannot be confirmed and restore is temporarily unavailable (preview and confirmation are refused; other pages and existing restore records stay available); supply the file and take a new full backup. Full backups still complete, but the log warns that such a backup cannot be restored in the application.
- **Exclusion**: a restore and a full backup exclude each other; no preview while a restore runs or is accepted.
- **Disk space**: preview checks every disk the restore will write to, including the backup disk. A shortage message identifies the disk and shows available and required space. Preview does not reserve space. Even ordinary activity afterwards can cause a check to fail before the switch.

**First start after an upgrade**: on an installation where restore is supported, the first start of this version creates `.crf-recovery-installation.json` beside the database and everyone has to sign in again once (older sign-ins lack the new installation marker and are no longer accepted). Installations where restore is unavailable keep their sessions.

**Startup results**: startup has three results: normal; restore unavailable only (`normal_unavailable`, everything else keeps working, for reasons including an unsupported platform or filesystem, an unsuitable directory layout, overlapping paths or a failed first initialization); or the whole application stays at the maintenance notice (503, no one can sign in or view restore records). An installation that never used restore is not blocked as a whole by an unsuitable directory layout (foreign-owned, group-writable or symlinked ancestors), a failed first initialization, a half-made backup control file or unrelated entries in the backup root; apart from finishing pending protection removals on a normal start, startup deletes no files, and once disk space returns restore becomes available on a later start. **Exception**: on Linux, a relative or absolute database, upload, history or backup path that passes through a symlink that cannot be resolved blocks the whole application, even if restore was never used; mount the disk and restart. A disk mounted directly at the configured path, or a link that points exactly at the mount directory (the empty directory still exists when the disk is missing), cannot be detected and would open as a new empty installation, so the disk must be mounted before the service starts (systemd `RequiresMountsFor` is the usual way). Startup stays blocked when recovery state exists or cannot be ruled out: for example recovery tables, marker files, reserved names, unreadable data, a link whose target is missing (such as an unmounted disk) or an incomplete control file next to existing backups. A first initialization that fails halfway (leaving partial state) also blocks and is not repeated silently: measured on a 2 MiB test volume, about 208–312 KiB free at the first start blocked even after space was freed, while 200 KiB or less and 320 KiB or more did not block. Operator advice: make sure there is clearly more free space (at least some MiB) on the data and backup volumes before the first start after the upgrade. There is no in-app way out of this state; hand it to the system owner.

**Steps**: ask everyone to save their work first. Users, passwords, permissions, projects and managed files return to the selected point in time; the backup library and system configuration do not. Choose the target, enter an administrator account of that backup and its password at that time, read **回档影响** and confirm once more (the preview is valid for 10 minutes). Afterwards sign in with an account from the relevant time and check the result under **回档记录** (restore records).

**Consequences**

- Once the switch starts, all logins and Agent credentials are invalidated (on rollback too); an abort before the switch leaves them unchanged.
- Accounts deleted or demoted after the backup, and old passwords that were changed, work again after a restore; check administrators and disabled accounts at once.
- Each restore first saves a pre-restore protection; at most four are kept (up to 100000 active projects are accepted; full backups still stop at 10000). With four kept, a restore can still start: the preview names, by its UTC time, the earlier protection that will be deleted automatically when this restore completes (or fails and is rolled back), and the last confirmation repeats the time; after an interrupted restore that a restart rolls back, it is deleted at the next normal start after that; the deletion is permanent, so that state can no longer be restored; the protection you chose this time is never deleted. An abort before the switch deletes no earlier protection (its own leftovers are removed at the next normal start); a restore that stops at the maintenance notice deletes no protection. An earlier protection is deleted only after the restore ends, so it frees no space beforehand; a shortage of space refuses the restore. The restore record that once saved this protection then says that its protection was deleted automatically. If the files of one protection cannot be deleted yet, new restores are refused and the page says an earlier pre-restore protection has not finished deleting: restart the application once and it continues the deletion on a normal start; if it still appears after the restart, ask the system administrator to check the log, and do not delete `.crf-recovery-` files by hand on your own (the log gives the category and the reason, not file names).
- Before starting, a restore is refused if an ordinary request or a screenshot job has already run for more than 1 minute (the service keeps running, nothing changes, the log reason is `stale_request_ticket`, try again later); long uploads, downloads and Word rendering also trigger this. After closing admission to new requests, the service waits up to 3 minutes for running requests to end; avoid periods with large downloads, exports or imports. Queued Word screenshots do not start once admission is closed and fail with a maintenance message; a running one finishes. If the wait times out, a later check fails or the restore is cancelled, the restore aborts before the switch and current data is not replaced; however, after a wait timeout, after a later failed check, and in practice always once an earlier restore has been done (retained files prevent the same process from serving again), an application restart is usually needed to use the service again. The service may keep showing the maintenance notice; use the steps below to decide whether a restart is needed.
- When the page shows **结果未确认** (outcome not confirmed), do not submit again; keep the request ID and use **刷新回档状态** (refresh restore status) later to check **回档记录**. The page never resends confirmation automatically.
- If automatic recycle-bin cleanup is on, recycled projects in the backup keep their old deletion time and may be deleted for good soon after the restore; turn cleanup off first to keep them.
- After a restore, automatic quick-history records are aged by the current date. With an age limit set, the next cleanup may delete expired automatic records; the newest one of each project and records used by a valid restore preview are kept. To keep them, turn off or extend the age limit before the restore.

**After an interruption**: if the process exits unexpectedly or is forcibly ended, the next start handles it automatically: an interruption before the switch cancels the restore, one after the switch rolls back to the state before the restore. A rollback takes up to 10 minutes per attempt and at most two attempts per request; one process tries once, and a forcibly ended process also uses an attempt. The port stays closed while this runs. Once automatic recovery succeeds, administrators can sign in immediately and check the final result under **回档记录**. One more restart is needed to allow another restore and resume scheduled backups, automatic snapshots and recycle-bin cleanup. If the service cannot confirm a safe state and still shows the maintenance notice, no one can sign in or view the restore records. Follow the steps below.

**When the service returns the maintenance notice** (administrators and on-call operators), decide in this order:

1. **Wait first**: while a restore or rollback may still be running (for example `recovery_in_progress`, or a restore was just confirmed), wait up to about 40 minutes (estimated from the 30-minute restore and 10-minute rollback budgets, not a guaranteed completion time); do not restart meanwhile.
2. **Read the log** `journalctl -u crf-editor`: if one of these warnings belongs to this operation, restart once (the restore ended before the switch or the new state is proven; this uses none of the rollback attempts): `system recovery aborted; a restart is needed to serve again`, `system recovery aborted; the configuration changed, restart the application`, `background jobs were not fully restarted; restart the application`, `background jobs were not restarted:`. Other lines containing `restart the application` do not count. After a start finishes an interrupted restore, a warning `startup recovery finished: outcome=...` appears (`aborted_before_switch`: data unchanged; `rolled_back`: returned to the state before the restore, everyone must sign in again); the service is usable, and one more restart as that line says resumes restore, scheduled backups and automatic snapshots.
3. **The panel says a restart is required** (`restart_required`): restart once so the background jobs run again.
4. **In every other case**, or if the notice is still there after that one restart: leave everything as it is, do not restart again, do not do an ordinary restart, upgrade, backup, uninstall or log cleanup, and do not resend the restore request. In such a 503 response the `code` field is one of two public codes:

| Code | Meaning | Not proof of |
| --- | --- | --- |
| `recovery_blocked` | Safe service cannot be established: a startup check failed, another instance holds the lock, or a restore/rollback did not prove a safe end. | That a restore ran, that data is damaged, or that a rollback finished. |
| `recovery_in_progress` | A restore or rollback is running, or files are being re-checked to serve again. | That a particular request succeeded, or that a restore completed or failed. |

**Hand over to the system owner** (keep everything as it is): do not open, delete or change the database and its `-wal`, `-shm` and `-journal` files, anything whose name contains `.crf-recovery-` in the database, upload or history directories, `crf-recovery-lifecycle.lock` beside the database, or the whole backup directory. The restore log may give a reason code (for example `lock_busy`) without identifying the cause. Keep any `preview-*` or `protection-*` directories left under `recovery/scratch` in the backup directory after a crash (mode 0700, containing a full database copy); the application does not clean them up automatically. Give the observation time with time zone, version, visible notice or code, last known good time and whether a second instance may have been started; the system owner decides whether and how diagnosis is done, and diagnosis is not permission to repair. Do not attach configuration, passwords, tokens, databases, raw logs or screenshots containing personal data.

**Limits**: space estimates do not cover thin provisioning, shared storage pools or filesystem blocks larger than 4 KiB. Real power loss, truly full disks, separate physical mounts and completing preflight within 10 minutes for databases close to 8 GiB have not been verified; a database over 8 GiB is refused; there is no offline repair; this applies only to an online installation that starts and can save a protection. Transient shortages such as too many open files or insufficient memory refuse only the current request with 503 and do not lock the service. A restore waits at most 3 minutes for running requests; if one is still open the service stays at the maintenance notice until a restart, with no data change. If port 8888 is reachable directly, a client can cause this without signing in by repeatedly opening slow requests (an unfinished request body or unread response, each younger than 1 minute at the check); behind Nginx with its default buffering this is hard, but a signed-in user can still do it by starting many long jobs (for example Word exports of up to 120 seconds) in the last minute before a restore. Advice: let the application listen on loopback only behind Nginx, restore in a quiet period, and have server access ready to restart the service (Nginx buffering is general knowledge, not tested here). Deleting an earlier protection is permanent; repeated restores that fail and roll back can also replace earlier protections (the chosen target excepted). If deletion fails and still cannot finish after a restart, new restores stay refused until it is solved; the system administrator checks the log.

### Word Document Export Format

The exported Word document contains:

- **Cover Page**: Trial name, version number, protocol number, center number, screening number, etc.
- **Table of Contents**: Pre-rendered entries visible on open with clickable navigation (entry text and page numbers are cached results from export time; after editing the document body, refresh them with Word's normal "Update entire table" action); real page numbers are baked in when exported on a server with LibreOffice, otherwise non-empty fallback numbers are shown and corrected after updating fields in Word
- **Form-Visit Distribution Diagram**: Matrix table showing form-visit associations (this fixed heading is not numbered)
- **Form Content**: Detailed form field definitions and controls; form titles use Word's native automatic numbering (one single-level decimal list per document), and the title text is the raw form name — inserting, deleting, or moving form titles within the same numbered list in Word recalculates the numbers automatically, with no manual renumbering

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

> If a page or an API answer shows a maintenance message, read [System Restore](#system-restore) first; checking status and logs still works, do log cleanup only after maintenance has ended.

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

Deploy `dist/asset-manifest.json` along with the build. Only listed assets receive one-year caching. If the manifest is missing, the backend requires revalidation. Deploy new filenames from each build rather than replacing files under the same name. The entry page is not cached; other assets require revalidation. The Nginx example enables gzip for JS, CSS, SVG and JSON only under static asset paths, not for dynamic APIs. Apply it manually to existing sites. Keep ZIP, DOCX and database downloads uncompressed: full backup downloads require an exact `Content-Length`.

> Note: whichever option you use, stop any manually started instance (`nohup` / `python main.py`) before enabling the service, or you will hit a port conflict.
>
> Caution: when port 8888 is exposed directly, anyone (without signing in) can repeatedly open slow requests, making a restore fail and possibly leaving the service at the maintenance notice until a restart; prefer having the backend listen on loopback only behind Nginx, restore in a quiet period, and keep server access ready to restart the service (see [System Restore](#system-restore)).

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

> If a page or an API answer shows a maintenance message, read [System Restore](#system-restore) first; do not upgrade or restart.

```bash
git pull
cd frontend && npm ci && npm run build   # for subpath deployment: VITE_BASE_PATH=/crf/ npm run build
cd ../backend && <venv-python> -m pip install -r backend/requirements.txt
sudo systemctl restart crf-editor
```

After upgrading to a version with quick design history, restarting the service turns on automatic quick history by default (a startup round attempts an initial snapshot for each owned active project without one, then a round runs every 300 seconds). There is no switch for snapshots alone: `CRF_DISABLE_BACKGROUND_JOBS=1` also turns off recycle-bin auto cleanup, the expiry cleanup of unfinished Word imports and the full-system backup daily scheduler/manual host. Before upgrading, read the capacity, availability and stopping notes under *Quick Design History and Project Repair*, and check any existing `design_history` section in `config.yaml` (misspelled or unknown fields fail startup). The full-system backup root defaults to `system_backups/` beside the database and can be set with `CRF_STORAGE_SYSTEM_BACKUP_PATH`; its policy and defaults live in its external control store — see *Full System Backup*. See *System Restore* for its first-start, directory and version requirements. If the database path contains `?`, the upgraded application may refuse to start and prints in the log what to do; stop the service first (`systemctl stop crf-editor`) and follow that text.

### Backup

> If a page or an API answer shows a maintenance message, read [System Restore](#system-restore) first; do not stop the service or copy or move the database and backup directories.

State to protect: the original runtime database (normally `database/`, not a UI-exported product exchange file), `uploads/`, the entire private `CRF_STORAGE_DESIGN_HISTORY_PATH` directory (default `database/design_history/`), the full-system backup private root `CRF_STORAGE_SYSTEM_BACKUP_PATH` (default `database/system_backups/`, holding its control DB and sets), and `config.yaml` / `/etc/crf-editor/crf-editor.env` (configuration/secrets). Archive indexes and originals must be protected as one state set. In-app full-system backup provides consistent sealed sets, but does not replace controlled off-host protection of the operating directory/configuration; system restore also writes `recovery/` under the backup root and creates `.crf-recovery-installation.json` and `crf-recovery-lifecycle.lock` beside the database, which should be protected with the operating directory as well; for restoring a whole set see *System Restore*.

With SQLite WAL, copying `*.db` alone can miss unmerged changes. During an explicitly approved maintenance window, stop the service (`systemctl stop crf-editor`) and protect database/uploads/private archives/full-system backup root consistently. `sqlite3 database/crf_editor.db ".backup '/backup/path/crf_editor.db'"` creates a consistent online database copy, but alone does not provide cross-resource database/file consistency and is not full archive disaster recovery. In-app **Backup and Archives** → **Full System Backup** can create and download a verified full set; for restoring a whole set see *System Restore*; OS-level recovery and external storage are outside this feature.

Quick design history (scheduled snapshots, pre-restore protection snapshots, restore reviews and receipts) lives in the runtime database, is backed up with it and makes the database file grow; product `.db` exports never include it. Project repair only returns one project's design to a quick record and does not replace database and file backups.

### Uninstall

> If a page or an API answer shows a maintenance message, read [System Restore](#system-restore) first; do not uninstall the service.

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
- Quick design history's project leases and concurrency slot are process-local, so single-process, single-instance deployment is still required; full-system backup likewise requires a single process/instance (its sole control-store owner and managed-file removal guard cover only this process's paths, not multiple instances or external edits) and trusts the service UID / root and filesystem content. Before upgrading a non-test environment (restart enables both jobs by default), decide whether the disk growth of quick history (insufficient free space blocks new captures and restores; below 1 GiB this affects every project) is acceptable, adding a size rule to the retention policy if needed; a project with a large history needs its quick history cleaned up before permanent deletion; also confirm the full-system backup root permissions (0700, owned by the service account), disk capacity (16 GiB set cap, 8 GiB database cap, same-device 1 GiB + 2× C6 headroom) and whether background jobs should be disabled (`CRF_DISABLE_BACKGROUND_JOBS=1`). The two features' control/policy stores and the business database are kept separately and cannot substitute for each other. System restore likewise requires a single process/instance, Linux, production mode, and database, upload, history and backup directories on ext4, xfs or btrfs with no symbolic links in their paths and the required directory ownership and permissions; it writes `recovery/` under the backup root, and needs extra disk space for pre-restore protection. See *Quick Design History and Project Repair*, *Full System Backup* and *System Restore*.

## Controlled MCP Editing Tools (Agent Access)

Project owners can hand ten controlled editing tools to AI agents through the standard MCP (Model Context Protocol):

- Read-only tools: `crf_list_projects` / `crf_get_project_outline` / `crf_get_form_detail` / `crf_search_field_definitions` / `crf_get_reference_impact`
- Write tools: `crf_add_form_field` / `crf_update_form_field_instance` / `crf_reorder_form_fields` / `crf_preview_shared_definition_change` / `crf_apply_shared_definition_change`

**Credential issuance (owner action)**: as a regular user with a project selected, open the top-bar 「设置」 (Settings) dialog, click 「Agent 授权」 on the 「当前项目」 (current project) row, and issue an agent credential in the 「Agent 访问」 (Agent Access) window that opens (read / read-write, 1–168 hour validity, at most 20 active per project). The entry is disabled while no project is selected and is not offered in the administrator's settings; closing Settings, switching or deleting the project, logging out, or session expiry closes the 「Agent 访问」 window and clears any one-time token. The token is shown once at issuance and can be copied; credentials can be soft-revoked at any time. Agent credentials (with the `crfag_` prefix) and browser login tokens are mutually exclusive, and a credential only reaches the project it was issued for.

**Write-safety mechanisms**:

- Local write tools (add / instance patch / reorder / shared preview) carry an idempotent `request_id` identity: the same `request_id` with the same arguments only replays the existing outcome and never writes twice; the same `request_id` with different arguments → 409 `IDENTITY_REUSED` (a new `request_id` is required). After a response timeout the adapter performs at most one fixed lookup: `POST /api/agent/operations/{request_id}` carrying the original tool name and arguments — a hit returns the original result envelope; `IDENTITY_REUSED` means this call did not run (use a new `request_id`); `UNKNOWN_OUTCOME` (no result) is not proof of failure — retry with the same `request_id`. The shared-change apply keeps the server's `change_id` as its idempotent identity — on an unknown timeout retry the same tool with the same `change_id`, never a new proposal. The adapter never switches to a new identity on its own.
- Writes verify `expected_project_fingerprint` (a canonical project-content fingerprint); a concurrent browser-side edit invalidates the fingerprint and the write is rejected (409).
- Shared field-definition changes follow preview → owner approval → apply: proposals expire after 10 minutes, approval binds the displayed content digest, and a proposal auto-invalidates once the field is edited again on the browser side; a credential can only apply proposals it created itself. The owner list/detail show an execution status derived from persisted apply evidence (not executed / executed) — an internally completed command is never misreported as applied. When an administrator restores a project, every pending or approved-but-unapplied proposal of that project is permanently retired; with too many proposals, an administrator can first retire proposals that expired at least 2 hours ago (see *Quick Design History and Project Repair*). Neither administrator action goes through the Agent tool interface, and applied results and replays are unaffected.
- The 「Agent 访问」 (Agent Access) window width is bounded by the viewport (860px desktop maximum, never overflowing narrow screens); long digests/impact content wrap or scroll within their own regions.
- After an agent edits through MCP, an already-open web workbench does not refresh automatically (no push or polling) — click the top-bar 「刷新数据」 button.

**stdio adapter**: `agent_bridge/` ships an official MCP SDK stdio adapter (closed tool allowlist, startup-time tool schema format and local-reference validation, 1 MiB response bound, HTTPS enforced, no automatic retries); setup and client wiring are documented in `agent_bridge/README.md`.

**Credential and audit isolation**: the three agent tables (credentials, operations, audit) are server-private state — they never enter any exported database (exports copy only product data) and are not inherited by project copy / import / merge.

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

C6 history/policy/explicit-deletion unit/API regressions (isolated synthetic data only, without capture or scale measurements):
```bash
cd backend
python -m pytest tests/test_design_quick_reader.py tests/test_design_quick_history_api.py -q
python -m pytest tests/test_design_quick_retention.py tests/test_design_quick_cleanup_preview_api.py -q
python -m pytest tests/test_design_quick_policy_config.py tests/test_design_quick_policy_api.py -q
python -m pytest tests/test_design_quick_delete_api.py -q
```

C6 storage, automatic-capture and project-repair regressions (also isolated synthetic data only, including real two-connection SQLite concurrency and fault-injection cases):
```bash
cd backend
python -m pytest tests/test_design_quick_codec.py tests/test_design_quick_models.py tests/test_design_quick_guards.py tests/test_design_quick_storage.py tests/test_design_quick_exchange.py tests/test_design_quick_purge.py -q
python -m pytest tests/test_design_quick_capture.py tests/test_design_quick_capture_cleanup.py tests/test_design_quick_round.py tests/test_quick_history_loop.py -q
python -m pytest tests/test_design_restore_plan.py tests/test_design_restore_preview_api.py tests/test_design_restore_preview_concurrency.py -q
python -m pytest tests/test_design_proposal_retirement_api.py tests/test_design_restore_apply.py tests/test_design_restore_apply_api.py tests/test_design_restore_apply_concurrency.py tests/test_design_restore_apply_graph.py tests/test_design_restore_apply_guards.py -q
```

C7 full-system backup regressions (isolated synthetic temporary databases/files only; never touch production data or the 8888 service):
```bash
cd backend
python -m pytest tests/test_system_backup_capture.py tests/test_system_backup_pairs.py tests/test_system_backup_inventory.py tests/test_system_backup_publication.py tests/test_system_backup_concurrency.py -q
python -m pytest tests/test_system_backup_reader.py tests/test_system_backup_transport.py -q
python -m pytest tests/test_system_backup_api.py tests/test_system_backup_jobs.py tests/test_system_backup_scheduler.py tests/test_system_backup_retention.py -q
python -m pytest tests/test_system_backup_control.py tests/test_system_backup_manifest.py tests/test_system_backup_storage_safety.py tests/test_system_backup_config.py -q
python -m pytest tests/test_system_backup_guard.py tests/test_system_backup_file_mutations.py tests/test_system_backup_file_publication.py -q
python -m pytest tests/test_system_backup_integration.py -q  # real synthetic engine/reader/API/retention integration
cd frontend
node --test tests/systemBackupIntegration.test.js tests/systemBackups.test.js tests/useApiSystemBackupDownload.test.js
npm run test:component -- tests/component/SystemBackupsPanel.spec.js tests/component/SystemBackupsHost.spec.js
```
The full-system backup integration tests use synthetic temporary databases/files and synthetic DOCX/PNG bytes, driven through the real FastAPI test app, real control store/reader/retention flow; the frontend node:test integration drives the real composable and `useApi` transport against synthetic HTTP contract responses, starts no real browser or backend process, and does not represent native Word/WPS or production-scale acceptance.

Capture-round and restore timing measurements are skipped by default and run only with an explicit `CRF_C6_S2B_MEASURE=1` (`tests/test_design_quick_round_measurement.py`), `CRF_C6_S3A_MEASURE=1` (`tests/test_design_restore_preview_measurement.py`) or `CRF_C6_S3B_MEASURE=1` (`tests/test_design_proposal_retirement_measurement.py`, `tests/test_design_restore_apply_measurement.py`) plus `-s`. They use synthetic temporary databases and only record timings, never passing or failing on them (in the S3a/S3b measurements, a write-lock hold or wait reaching 5 seconds is flagged `stop` in the result for a human decision), and do not represent production performance.

The C6 storage-component scale case is skipped by default. This opt-in is warm-cache-biased, and is only for an isolated WSL2/Linux development environment:
```bash
cd backend
CRF_C6_F2_SCALE=1 python -m pytest tests/test_design_quick_scale.py -q -s
```
It uses synthetic temporary databases to measure storage, three exports and both final-purge callers, not job/restore/production performance. Allow tens of GB of free space. Insufficient space, invalid observations or a risk threshold fail the case rather than count as a passed skip. Its JSON names the generated DB/export paths. **The test itself does not delete these large files, but the OS may clean its temporary directory at boot or by age**; `/tmp` is not durable evidence storage. Back up required evidence first; deletion or bulk DB copying needs separate confirmation. Ordinary tests retain the automatic isolation/cleanup described above.

Run the small-file observation-tool regressions without creating those scale databases:
```bash
cd backend
python -m pytest tests/test_design_quick_measurement.py tests/test_design_quick_cold.py -q
```
Linux cases verify file residency and block-read counters using newly created small temporary files only, never a global cache purge. Unsupported filesystems must be classified as invalid, not a cold pass. Large guest-cold measurements use the distinct `CRF_C6_F2_SCALE=guest-cold` value. **Do not set markers to bypass review.** Before running, record the human's evidence-class decision, confirm the virtual disk's host drive, confirm a quiet guest, and provide an existing evidence directory outside OS temp. Operator markers are `CRF_C6_F2_EVIDENCE_CLASS` (`diagnostic-only`, or explicitly risk-accepted `guest-only-accepted`), `CRF_C6_F2_CONFIRMED_HOST_MOUNT` (no default drive), `CRF_C6_F2_EVIDENCE_DIR`, and `CRF_C6_F2_QUIET_GUEST=1`; markers are not authorization.

Cold tools cross-check Linux residency with actual process/device reads, bind start/end source hashes and exclusively publish bounded environment/result/hash-manifest JSON. Capture the full console log separately in that evidence directory during an explicitly authorized run. Exports read only product data, so their expected cold bytes are the product read floor (schema plus product table pages, indexes excluded), recorded in the result; this proves product reads came from disk, not that the whole history file was read. WSL2 evidence is at most **guest-cold, Windows host/VHDX cache uncontrolled**: not strict cold, production-like acceptance or permission to start S2. Existing stops remain: writer hold/probe wait at least 5 seconds, any export failure or paired export increment at least 5 seconds, or incremental temp space over 1.5 times retained quick bytes. Do not repeat a STOP to select a passing run. Invalid source/sampling/cache evidence is not a pass either.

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
