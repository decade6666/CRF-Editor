"""数据模型包"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """所有模型的基类"""

    pass


from .codelist import CodeList, CodeListOption

from .agent_access import AgentAuditEvent, AgentCredential, AgentOperation
from .design_baseline import DesignBaseline, DesignBaselineArtifact, DesignBaselineCapture
from .design_quick import (
    DesignQuickReview,
    DesignQuickSafetyState,
    DesignQuickSnapshot,
    DesignQuickStatus,
    DesignRestoreRequest,
)

from .field import Field

from .field_definition import FieldDefinition

from .form import Form

from .form_field import FormField
from .organization_preset import OrganizationPreset

from .project import Project

from .unit import Unit

from .user import User

from .visit import Visit

from .visit_form import VisitForm


__all__ = [
    "AgentAuditEvent",
    "AgentCredential",
    "AgentOperation",
    "Base",
    "CodeList",
    "CodeListOption",
    "DesignBaseline",
    "DesignBaselineArtifact",
    "DesignBaselineCapture",
    "DesignQuickReview",
    "DesignQuickSafetyState",
    "DesignQuickSnapshot",
    "DesignQuickStatus",
    "DesignRestoreRequest",
    "Field",
    "FieldDefinition",
    "Form",
    "FormField",
    "OrganizationPreset",
    "Project",
    "Unit",
    "User",
    "Visit",
    "VisitForm",
]
