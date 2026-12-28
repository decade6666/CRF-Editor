from __future__ import annotations

import pytest

from src import schemas
from src.models import agent_access as agent_access_models
from src.repositories.base_repository import BaseRepository
from src.repositories.field_definition_repository import FieldDefinitionRepository
from src.repositories.form_field_repository import FormFieldRepository
from src.repositories.project_repository import ProjectRepository
from src.schemas import agent_access as agent_access_schemas
from src.schemas import field as field_schemas
from src.services import agent_access_service
from src.services.docx_import_service import DocxImportService


@pytest.mark.parametrize(
    "owner,prefix,suffix",
    [
        (BaseRepository, "get_", "all"),
        (FieldDefinitionRepository, "get_by_", "variable_name"),
        (FieldDefinitionRepository, "list_with_", "filters"),
        (FormFieldRepository, "get_by_form_", "and_definition"),
        (ProjectRepository, "get_", "recycle_bin"),
        (ProjectRepository, "get_by_", "name"),
        (ProjectRepository, "get_with_", "visits"),
        (agent_access_models, "default_", "expiry"),
        (agent_access_schemas, "AgentChange", "ProposalDetail"),
        (agent_access_schemas, "AgentChange", "ImpactItem"),
        (field_schemas, "FormField", "Update"),
        (schemas, "FormField", "Update"),
        (agent_access_service, "require_project_", "in_scope"),
        (DocxImportService, "parse_", "preview"),
    ],
)
def test_dead_definitions_are_removed(owner, prefix: str, suffix: str) -> None:
    assert not hasattr(owner, prefix + suffix)
