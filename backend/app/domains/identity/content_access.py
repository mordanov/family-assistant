"""Member content policy, applied in SQL before records or references leave storage."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import SQLColumnExpression, and_, or_, select
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import ApiError, ErrorCode
from app.domains.identity.models import ROLE_MEMBER, User


@dataclass(frozen=True, slots=True)
class ContentAccess:
    family_id: UUID
    member_id: UUID

    def _in_family(self, family_id: SQLColumnExpression[UUID]) -> ColumnElement[bool]:
        active_membership = (
            select(User.id)
            .where(
                User.id == self.member_id,
                User.family_id == self.family_id,
                User.role == ROLE_MEMBER,
                User.status == "active",
            )
            .correlate(None)
            .exists()
        )
        return and_(family_id == self.family_id, active_membership)

    def visible(
        self,
        family_id: SQLColumnExpression[UUID],
        visibility: SQLColumnExpression[str],
        owner_id: SQLColumnExpression[UUID | None],
    ) -> ColumnElement[bool]:
        return and_(
            self._in_family(family_id),
            or_(
                visibility == "family",
                and_(visibility == "private", owner_id == self.member_id),
            ),
        )

    def owned(
        self,
        family_id: SQLColumnExpression[UUID],
        visibility: SQLColumnExpression[str],
        owner_id: SQLColumnExpression[UUID | None],
    ) -> ColumnElement[bool]:
        return and_(self.visible(family_id, visibility, owner_id), owner_id == self.member_id)


def record_or_404[T](record: T | None) -> T:
    if record is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    return record
