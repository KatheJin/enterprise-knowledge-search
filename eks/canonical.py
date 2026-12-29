"""Dataset-independent value objects and canonical bytes, format v1."""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue


def serialize(fields: dict) -> str:
    return json.dumps(
        {"v": 1, **fields},
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def instant(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat(timespec="microseconds")


class CanonicalInput(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)

    source_id: UUID
    external_id: str = Field(min_length=1)
    release_id: UUID
    event_key: str = Field(min_length=1)
    body: str
    parser_revision: str = Field(min_length=1)
    title: str | None = None
    source_metadata: dict[str, JsonValue] | None = None
    language: str | None = None
    language_source: str | None = None
    source_locator: str | None = None
    source_revision: str | None = None
    source_created_at: AwareDatetime | None = None
    source_updated_at: AwareDatetime | None = None
    raw_payload: bytes | None = Field(default=None, repr=False)

    def content_json(self) -> str:
        return serialize({"title": self.title, "body": self.body})

    def metadata_json(self) -> str:
        return serialize(
            {
                "source_metadata": self.source_metadata,
                "language": self.language,
                "language_source": self.language_source,
                "source_locator": self.source_locator,
                "source_revision": self.source_revision,
                "source_created_at": instant(self.source_created_at),
                "source_updated_at": instant(self.source_updated_at),
                "parser_revision": self.parser_revision,
            }
        )

    def raw_digest(self) -> bytes | None:
        return None if self.raw_payload is None else hashlib.sha256(self.raw_payload).digest()


@dataclass(frozen=True)
class ImportResult:
    document_id: UUID
    revision: int
    replayed: bool
    restored: bool = False
