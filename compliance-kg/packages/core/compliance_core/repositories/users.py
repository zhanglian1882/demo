"""用户仓储（系统管理页使用，租户隔离）。"""

from __future__ import annotations

from sqlalchemy import select

from compliance_core.models import User
from compliance_core.repositories.base import TenantScopedRepository


class UserRepository(TenantScopedRepository):
    def list(self, *, limit: int = 200, offset: int = 0) -> list[User]:
        stmt = (
            self._scoped(User)
            .order_by(User.created_at.asc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(stmt))

    def get(self, user_id: str) -> User | None:
        stmt = self._scoped(User).where(User.id == user_id)
        return self.session.scalars(stmt).first()

    def get_by_email(self, email: str) -> User | None:
        stmt = self._scoped(User).where(User.email == email)
        return self.session.scalars(stmt).first()

    def create(
        self,
        *,
        email: str,
        display_name: str,
        role: str,
        is_active: bool = True,
    ) -> User:
        user = User(
            tenant_id=self.tenant_id,
            email=email,
            display_name=display_name,
            role=role,
            is_active=is_active,
        )
        self.session.add(user)
        self.session.flush()
        return user

    def set_role(self, user: User, role: str) -> User:
        user.role = role
        self.session.flush()
        return user

    def set_active(self, user: User, is_active: bool) -> User:
        user.is_active = is_active
        self.session.flush()
        return user
