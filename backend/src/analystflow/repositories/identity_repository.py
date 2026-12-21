"""SQLAlchemy repository for reading and provisioning users and identities."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from analystflow.repositories.identity_models import UserIdentityModel, UserModel


class IdentityRepository:
    """Parameterized data-access repository for `users` and `user_identities`."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_user_by_id(self, user_id: str) -> UserModel | None:
        """Load a user record by internal UUID."""
        stmt = select(UserModel).where(UserModel.id == user_id)
        return self._session.scalars(stmt).first()

    def get_identity_by_issuer_subject(
        self, *, issuer: str, subject: str
    ) -> UserIdentityModel | None:
        """Load an identity link together with its mapped user by `(issuer, subject)`."""
        stmt = (
            select(UserIdentityModel)
            .options(joinedload(UserIdentityModel.user))
            .where(
                UserIdentityModel.issuer == issuer,
                UserIdentityModel.subject == subject,
            )
        )
        return self._session.scalars(stmt).first()

    def list_identities_for_user(self, user_id: str) -> list[UserIdentityModel]:
        """List all issuer/subject identity mappings attached to `user_id`."""
        stmt = select(UserIdentityModel).where(UserIdentityModel.user_id == user_id)
        return list(self._session.scalars(stmt).all())

    def add_user_and_identity(self, *, user: UserModel, identity: UserIdentityModel) -> None:
        """Stage a new user and linked identity in the active unit-of-work transaction."""
        self._session.add(user)
        self._session.flush()
        self._session.add(identity)
        self._session.flush()
