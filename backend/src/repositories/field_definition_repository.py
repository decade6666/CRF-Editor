"""FieldDefinition Repository"""

from typing import List


from sqlalchemy import select

from sqlalchemy.orm import Session, selectinload


from src.models.field_definition import FieldDefinition

from src.models.codelist import CodeList


from .base_repository import BaseRepository


class FieldDefinitionRepository(BaseRepository[FieldDefinition]):
    """字段定义 Repository"""

    def __init__(self, session: Session):

        super().__init__(session, FieldDefinition)

    def get_by_project_id(self, project_id: int) -> List[FieldDefinition]:
        """根据项目 ID 获取字段定义列表"""

        stmt = (
            select(FieldDefinition)
            .where(FieldDefinition.project_id == project_id)
            .options(selectinload(FieldDefinition.codelist).selectinload(CodeList.options))
            .options(selectinload(FieldDefinition.unit))
            .order_by(FieldDefinition.order_index, FieldDefinition.id)
        )

        return list(self.session.scalars(stmt).all())
