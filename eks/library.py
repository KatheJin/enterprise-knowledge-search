"""Discovery within the reader assignments held by a trusted server profile."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from eks.authorization import AccessDenied, AuthorizationService, Identity


@dataclass(frozen=True)
class Assignment:
    corpus: UUID
    actor: Identity
    kind: Literal["benchmark", "knowledge_base"]


@dataclass(frozen=True)
class Summary:
    id: UUID
    name: str
    kind: str
    documents: int
    covered: int
    epoch: int
    state: str
    searchable: bool


class Library:
    def __init__(self, auth: AuthorizationService, assignments: tuple[Assignment, ...]):
        self.auth = auth
        self.assignments = {a.corpus: a for a in assignments}
        if len(assignments) != len(self.assignments):
            raise ValueError("Ambiguous corpus scope")

    def select(self, corpus: UUID) -> Assignment:
        # Selection resolves an already held capability. Each consuming service
        # checks live access again, including when a saved choice is reused.
        if corpus not in self.assignments:
            raise AccessDenied()
        return self.assignments[corpus]

    def describe(self, corpus: UUID) -> Summary:
        a = self.select(corpus)
        try:
            with self.auth.authorized(a.actor, corpus, "read") as db:
                row = db.execute(text("SELECT * FROM library.summary()")).one_or_none()
                if row is None:
                    raise AccessDenied()
                if not row.published:
                    state = "unbuilt"
                elif row.covered != row.documents or not row.documents:
                    state = "stale"
                else:
                    state = "ready"
                return Summary(
                    corpus,
                    row.name,
                    a.kind,
                    row.documents,
                    row.covered,
                    row.epoch,
                    state,
                    row.covered > 0,
                )
        except SQLAlchemyError:
            raise AccessDenied() from None

    def list(self) -> list[Summary]:
        result = []
        for corpus in self.assignments:
            try:
                result.append(self.describe(corpus))
            except AccessDenied:
                continue
        return result
