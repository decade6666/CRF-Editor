"""Finite, complete classification of browser design mutation declarations."""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

import pytest

from src.design_dependencies import CORE_MUTATIONS, IDENTITY_MUTATIONS, INVALIDATION_METADATA
from test_restore_write_guard import IDENTITY_CASES

pytestmark = pytest.mark.unit
ROUTERS = Path(__file__).resolve().parents[1] / "src" / "routers"
DOMAIN_MODULES = frozenset(
    {"projects", "forms", "fields", "visits", "codelists", "units", "import_template", "import_docx", "export"}
)
REALM_EXCLUDED_MODULES = {
    "admin": "administrator account/recycle/settings controls",
    "design_baselines": "current-admin private history, separate reviewed gate",
    "recycled_quick_history": "current-admin recycled-project quick-history pre-cleanup realm, separate reviewed gate",
    "agent_access": "browser owner credential/proposal protocol",
    "agent_tools": "agent credential/fingerprint/idempotency protocol",
    "auth": "login/session/account authority",
    "settings": "application template configuration",
    "organization_presets": "administrator institution presets",
    "template_fields": "read-only template search",
    "system_backups": "current-admin private system-backup admin realm, separate reviewed gate",
    "system_recovery": "current-admin private whole-system restore realm, separate reviewed gate",
}
# Exemptions are semantic, not selected by verb or by absence in a guard set.
EXEMPT_MUTATIONS = {
    ("POST", "/projects/import/project-db"): "new project graph from external source",
    ("POST", "/projects/import/database-merge"): "new project graphs from external source",
    ("POST", "/projects/import/auto"): "new project graphs from external source",
    ("POST", "/projects/reorder"): "project container order, not restored design graph",
    ("POST", "/projects"): "new project",
    ("DELETE", "/projects/{project_id}"): "project container lifecycle",
    ("POST", "/projects/{project_id}/copy"): "new project from current server source",
    ("POST", "/projects/batch-delete"): "project container lifecycle",
    ("POST", "/projects/{project_id}/forms/batch-references"): "read-only reference preflight",
    ("POST", "/projects/{project_id}/field-definitions/batch-references"): "read-only reference preflight",
    ("POST", "/projects/{project_id}/visits"): "fresh content, no previous target child",
    ("POST", "/projects/{project_id}/codelists"): "fresh content, transition metadata retained",
    ("POST", "/projects/{project_id}/codelists/batch-references"): "read-only reference preflight",
    ("POST", "/projects/{project_id}/units"): "fresh content, transition metadata retained",
    ("POST", "/projects/{project_id}/units/batch-references"): "read-only reference preflight",
    ("POST", "/projects/{project_id}/import-template"): "read-only external-source preview",
    (
        "POST",
        "/projects/{project_id}/import-template/execute",
    ): "source-only additive import; separately behavior-tested",
    ("POST", "/projects/{project_id}/import-docx/preview"): "upload/preview, no graph overwrite",
    ("POST", "/projects/{project_id}/import-docx/execute"): "source-only additive import; separately behavior-tested",
    ("POST", "/projects/{project_id}/import-docx/{temp_id}/screenshots/start"): "source screenshot rendering",
    ("POST", "/admin/cleanup-screenshots"): "admin temporary-resource cleanup realm",
    ("POST", "/projects/{project_id}/export/word"): "read/export, not formal capture or graph write",
}


def declarations(module: str) -> list[tuple[str, str]]:
    tree = ast.parse((ROUTERS / f"{module}.py").read_text())
    prefix = "/projects" if module == "projects" else ""
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            if not isinstance(decorator.func.value, ast.Name) or decorator.func.value.id != "router":
                continue
            method = decorator.func.attr.upper()
            assert method in {"GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"}, (
                f"unclassified route declaration style: {module}.{node.name}/{method}"
            )
            if method not in {"POST", "PUT", "PATCH", "DELETE"}:
                continue
            assert decorator.args and isinstance(decorator.args[0], ast.Constant)
            found.append((method, prefix + decorator.args[0].value))
    return found


def test_should_cover_every_router_module_once_and_reject_unlisted_realms() -> None:
    actual = {path.stem for path in ROUTERS.glob("*.py") if path.stem != "__init__"}
    assert not DOMAIN_MODULES & REALM_EXCLUDED_MODULES.keys()
    assert actual == DOMAIN_MODULES | REALM_EXCLUDED_MODULES.keys()
    assert (len(DOMAIN_MODULES), len(REALM_EXCLUDED_MODULES)) == (9, 11)
    assert all(REALM_EXCLUDED_MODULES.values())


def test_should_classify_all_sixty_seven_mutation_declarations_exactly_once() -> None:
    by_module = {name: declarations(name) for name in DOMAIN_MODULES}
    actual = [item for items in by_module.values() for item in items]
    assert {name: len(items) for name, items in by_module.items()} == {
        "projects": 9,
        "forms": 8,
        "fields": 14,
        "visits": 10,
        "codelists": 13,
        "units": 6,
        "import_template": 2,
        "import_docx": 4,
        "export": 1,
    }
    assert len(actual) == len(set(actual)) == 67
    classifications = list(CORE_MUTATIONS) + list(IDENTITY_MUTATIONS) + list(EXEMPT_MUTATIONS)
    assert all(count == 1 for count in Counter(classifications).values())
    assert set(actual) == set(classifications)
    assert (len(CORE_MUTATIONS), len(IDENTITY_MUTATIONS), len(EXEMPT_MUTATIONS)) == (19, 26, 22)


def test_should_match_exact_identity_matrix_with_dedicated_profile_ownership_and_orthogonal_copy_metadata() -> None:
    expected = {(method, path) for _, method, path, _, _ in IDENTITY_CASES}
    assert IDENTITY_MUTATIONS.keys() == expected
    assert {key for key, value in IDENTITY_MUTATIONS.items() if value == "profile"} == {
        ("PUT", "/projects/{project_id}/profile")
    }
    assert sum(value == "generic" for value in IDENTITY_MUTATIONS.values()) == 25
    assert INVALIDATION_METADATA & IDENTITY_MUTATIONS.keys() == {("POST", "/forms/{form_id}/copy")}
    assert not CORE_MUTATIONS & IDENTITY_MUTATIONS.keys()
    assert ("POST", "/visits/{visit_id}/forms/{form_id:int}") in IDENTITY_MUTATIONS


def test_should_not_attach_generic_writer_or_separate_auth_session_to_profile() -> None:
    from main import app
    from src.database import get_plain_session, get_session
    from src.dependencies import get_current_user
    from src.design_dependencies import design_scope

    route = next(route for route in app.routes if getattr(route, "path", None) == "/api/projects/{project_id}/profile")

    def calls(dependant: object) -> set[object]:
        return {dependant.call} | {call for child in dependant.dependencies for call in calls(child)}

    dependencies = calls(route.dependant)
    assert get_plain_session in dependencies
    assert not {get_session, get_current_user, design_scope} & dependencies
