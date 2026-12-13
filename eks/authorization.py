"""Internal authenticated context. No HTTP client supplies this object."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from eks.database import build_engine, transaction, verify_target
from eks.settings import Settings


@dataclass(frozen=True)
class Identity:
    tenant_id: UUID
    principal_id: UUID
    binding: SecretStr = field(repr=False)


class AccessDenied(PermissionError):
    def __init__(self):
        super().__init__("Access denied")


def bind_identity(session: Session, actor: Identity, corpus_id: UUID):
    if (
        not isinstance(actor, Identity)
        or not isinstance(actor.tenant_id, UUID)
        or not isinstance(actor.principal_id, UUID)
        or not isinstance(corpus_id, UUID)
        or not isinstance(actor.binding, SecretStr)
        or not actor.binding.get_secret_value()
    ):
        raise AccessDenied()
    session.execute(
        text("""
        SELECT set_config('eks.tenant_id', :tenant, true),
               set_config('eks.principal_id', :principal, true),
               set_config('eks.corpus_id', :corpus, true),
               set_config('eks.binding', :binding, true)
    """),
        {
            "tenant": str(actor.tenant_id),
            "principal": str(actor.principal_id),
            "corpus": str(corpus_id),
            "binding": actor.binding.get_secret_value(),
        },
    )


class AuthorizationService:
    def __init__(self, engine: Engine, settings: Settings):
        self.engine = engine
        self.settings = settings

    @contextmanager
    def authorized(
        self, actor: Identity, corpus_id: UUID, action: Literal["read", "import"]
    ) -> Iterator[Session]:
        """Admit one unit of work. RLS or the guarded operation checks again at use."""
        if action not in ("read", "import"):
            raise AccessDenied()
        with transaction(self.engine) as session:
            try:
                verify_target(session.connection(), self.settings)
                bind_identity(session, actor, corpus_id)
                allowed = session.scalar(
                    text("SELECT eks.allowed(:corpus, :action)"),
                    {"corpus": corpus_id, "action": action},
                )
            except (SQLAlchemyError, RuntimeError, ValueError):
                raise AccessDenied() from None
            if allowed is not True:
                raise AccessDenied()
            yield session


class LocalGrantManager:
    """Trusted local management entry point. Never install in the HTTP application."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def set_grant(
        self, manager: Identity, corpus_id: UUID, subject: UUID, *, read: bool, write: bool
    ):
        engine = build_engine(self.settings, migration=True)
        try:
            with transaction(engine) as session:
                verify_target(session.connection(), self.settings, migration=True)
                bind_identity(session, manager, corpus_id)
                session.execute(
                    text("SELECT eks.set_grant(:subject, :r, :w)"),
                    {"subject": subject, "r": read, "w": write},
                )
        except (SQLAlchemyError, RuntimeError, ValueError):
            raise AccessDenied() from None
        finally:
            engine.dispose()
