# 后端死代码与冗余清理

Parent: `12-22-code-slimming` (ownership map and session rules).

## Goal

Less backend code to read, with identical API behavior.

## Requirements

1. Delete definitions with no reference in source, scripts or tests:
   - repositories: `get_all`, `get_by_variable_name`, `list_with_filters`, `get_by_form_and_definition`, `get_recycle_bin`, `get_by_name`, `get_with_visits`
   - `models/agent_access.py` `default_expiry`; `schemas/agent_access.py` `AgentChangeProposalDetail`; `schemas/field.py` `FormFieldUpdate` and its re-export; `agent_access_service.py` `require_project_in_scope`; `docx_import_service.py` `parse_preview`
2. Remove unused imports and variables reported by `ruff check --isolated --select F401,F841` in: `agent_dependencies.py`, `models/`, `repositories/`, `schemas/field.py`, `routers/{admin,fields,import_template,organization_presets,template_fields,units}.py`, `services/{agent_access,agent_edit,agent_operation,agent_shared_change,import,recycle_bin_cleanup}_service.py`. Keep `__init__.py` re-exports and any import that tests or other modules reach through that file. Known case: `routers/agent_tools.py` (a C8 file) imports `AGENT_READ_RULE` and `AGENT_WRITE_RULE` through `agent_access_service.py`, so ruff's autofix there would break startup. Where an unused variable holds a call with an effect (for example `apply_shared_definition_changes`, `storage.read_safe`), keep the call.
3. `OrderService._reorder_batch` selects only IDs. Validation messages and results stay the same.
4. The three import endpoints in `routers/projects.py` share one error mapping. Codes, statuses, messages, temp-file removal and `await_with_drain` stay the same, and names that tests patch on the module stay patchable.
5. Replace `getattr(project, "db_type", None)`-style access with direct access in `routers/fields.py`, `field_profile_service.py`, `field_restore_service.py` and `project_clone_service.py`. Keep it in `import_service.py` and `project_import_service.py`, which read older external databases.

## Acceptance criteria

- [x] Every deleted name has zero remaining references, re-checked against current `main` and against integrated C8 (190c762).
- [x] The ruff command above reports nothing for the listed files apart from intentional re-exports.
- [x] Reorder tests cover success, duplicate, foreign and incomplete ID lists; import tests cover all three endpoints for each error type.
- [x] No existing test assertion is changed or removed. Full backend suite passes; coverage is at least 80% and not below the pre-change figure.

## Out of scope

C8 files, `system_backup_*`, the export files owned by `12-22-export-speedup`, `config.save_config`, and code referenced only by tests (see `12-22-post-c8-cleanup`).

## Handoff

Verification: [integrated evidence and scope](../12-22-code-slimming/implement.md).
