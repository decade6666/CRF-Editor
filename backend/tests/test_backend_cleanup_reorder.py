from __future__ import annotations

from typing import Optional

import pytest
from sqlalchemy import Integer, UniqueConstraint, create_engine, event, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from src.services.order_service import OrderService


class CleanupModelBase(DeclarativeBase):
    """测试专用 Base。"""


class CleanupItem(CleanupModelBase):
    __tablename__ = "cleanup_order_item"
    __table_args__ = (UniqueConstraint("scope_id", "order_index"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scope_id: Mapped[int] = mapped_column(Integer, nullable=False)
    order_index: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    CleanupModelBase.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as db_session:
        yield db_session

    engine.dispose()


def _seed(session: Session, orders: list[Optional[int]], scope_id: int = 1) -> list[CleanupItem]:
    items = [CleanupItem(scope_id=scope_id, order_index=order_index) for order_index in orders]
    session.add_all(items)
    session.flush()
    return items


def _orders_by_id(session: Session, scope_id: int = 1) -> dict[int, Optional[int]]:
    items = session.scalars(select(CleanupItem).where(CleanupItem.scope_id == scope_id)).all()
    return {item.id: item.order_index for item in items}


def test_reorder_batch_assigns_requested_order(session: Session) -> None:
    items = _seed(session, [3, 1, 2])

    OrderService.reorder_batch(
        session,
        CleanupItem,
        CleanupItem.scope_id == 1,
        [items[2].id, items[0].id, items[1].id],
    )
    session.flush()

    assert _orders_by_id(session) == {items[2].id: 1, items[0].id: 2, items[1].id: 3}


def test_reorder_batch_rejects_duplicate_ids_without_changing_state(session: Session) -> None:
    items = _seed(session, [1, 2, 3])
    before = _orders_by_id(session)

    with pytest.raises(ValueError, match="包含重复项"):
        OrderService.reorder_batch(
            session,
            CleanupItem,
            CleanupItem.scope_id == 1,
            [items[0].id, items[1].id, items[0].id],
        )

    assert _orders_by_id(session) == before


def test_reorder_batch_rejects_foreign_ids_without_changing_state(session: Session) -> None:
    items = _seed(session, [1, 2, 3])
    other_scope = _seed(session, [1], scope_id=2)
    before = _orders_by_id(session)

    with pytest.raises(ValueError, match="不属于当前作用域"):
        OrderService.reorder_batch(
            session,
            CleanupItem,
            CleanupItem.scope_id == 1,
            [items[0].id, items[1].id, other_scope[0].id],
        )

    assert _orders_by_id(session) == before
    assert _orders_by_id(session, scope_id=2) == {other_scope[0].id: 1}


def test_reorder_batch_rejects_incomplete_ids_without_changing_state(session: Session) -> None:
    items = _seed(session, [1, 2, 3])
    before = _orders_by_id(session)

    with pytest.raises(ValueError, match="ID 列表不完整"):
        OrderService.reorder_batch(
            session,
            CleanupItem,
            CleanupItem.scope_id == 1,
            [items[0].id, items[1].id],
        )

    assert _orders_by_id(session) == before


def test_reorder_batch_selects_only_ids(session: Session) -> None:
    items = _seed(session, [1, 2, 3])
    statements: list[str] = []

    def _capture(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        statements.append(statement)

    event.listen(session.bind, "before_cursor_execute", _capture)
    try:
        OrderService.reorder_batch(
            session,
            CleanupItem,
            CleanupItem.scope_id == 1,
            [items[0].id, items[1].id, items[2].id],
        )
    finally:
        event.remove(session.bind, "before_cursor_execute", _capture)

    selects = [statement for statement in statements if statement.lstrip().upper().startswith("SELECT")]
    assert len(selects) == 1, statements
    select_clause = selects[0].split("FROM", 1)[0]
    assert "cleanup_order_item.id" in select_clause
    assert "cleanup_order_item.order_index" not in select_clause
    assert "cleanup_order_item.scope_id" not in select_clause
