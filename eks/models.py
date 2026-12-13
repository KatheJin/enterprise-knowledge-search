"""SQLAlchemy mappings for the tenant-scoped canonical store."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKeyConstraint,
    Index,
    MetaData,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData(schema="eks")
    type_annotation_map = {int: BigInteger, str: Text, datetime: DateTime(timezone=True)}


def reference(table, *columns):
    keys = ["tenant_id", *columns]
    return ForeignKeyConstraint(keys, [f"eks.{table}.{key}" for key in keys])


class TenantScoped:
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True, sort_order=-100)


class Tenant(TenantScoped, Base):
    __tablename__ = "tenant"
    name: Mapped[str]
    policy_revision: Mapped[int] = mapped_column(server_default=text("0"))


class Principal(TenantScoped, Base):
    __tablename__ = "principal"
    __table_args__ = (reference("tenant"),)
    principal_id: Mapped[UUID] = mapped_column(primary_key=True)
    binding_digest: Mapped[bytes]


class TenantMembership(TenantScoped, Base):
    __tablename__ = "tenant_membership"
    __table_args__ = (reference("principal", "principal_id"),)
    principal_id: Mapped[UUID] = mapped_column(primary_key=True)
    active: Mapped[bool] = mapped_column(server_default=text("false"))
    can_manage: Mapped[bool] = mapped_column(server_default=text("false"))


class SourceInstance(TenantScoped, Base):
    __tablename__ = "source_instance"
    namespace: Mapped[str | None] = mapped_column(Text(collation="C"))
    __table_args__ = (reference("tenant"),)
    source_id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str]


class DatasetRelease(TenantScoped, Base):
    __tablename__ = "dataset_release"
    __table_args__ = (reference("tenant"),)
    release_id: Mapped[UUID] = mapped_column(primary_key=True)
    manifest_digest: Mapped[bytes]
    upstream_version: Mapped[str | None]


class Corpus(TenantScoped, Base):
    __tablename__ = "corpus"
    __table_args__ = (reference("tenant"),)
    corpus_id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str]


class CorpusGrant(TenantScoped, Base):
    __tablename__ = "corpus_grant"
    __table_args__ = (
        reference("tenant_membership", "principal_id"),
        reference("corpus", "corpus_id"),
    )
    principal_id: Mapped[UUID] = mapped_column(primary_key=True)
    corpus_id: Mapped[UUID] = mapped_column(primary_key=True)
    can_read: Mapped[bool] = mapped_column(server_default=text("false"))
    can_import: Mapped[bool] = mapped_column(server_default=text("false"))


class Document(TenantScoped, Base):
    __tablename__ = "document"
    __table_args__ = (
        reference("source_instance", "source_id"),
        UniqueConstraint("tenant_id", "source_id", "external_id"),
        ForeignKeyConstraint(
            ["tenant_id", "document_id", "current_revision"],
            [
                "eks.document_version.tenant_id",
                "eks.document_version.document_id",
                "eks.document_version.revision",
            ],
            name="current_version_fk",
            deferrable=True,
            initially="DEFERRED",
            use_alter=True,
        ),
    )
    document_id: Mapped[UUID] = mapped_column(
        primary_key=True, server_default=func.gen_random_uuid()
    )
    source_id: Mapped[UUID]
    external_id: Mapped[str] = mapped_column(Text(collation="C"))
    current_revision: Mapped[int]
    tombstoned_at: Mapped[datetime | None]


class DocumentVersion(TenantScoped, Base):
    __tablename__ = "document_version"
    __table_args__ = (
        reference("document", "document_id"),
        UniqueConstraint("tenant_id", "version_id"),
    )
    document_id: Mapped[UUID] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    version_id: Mapped[UUID] = mapped_column(server_default=func.gen_random_uuid())
    title: Mapped[str | None]
    body: Mapped[str]
    content_hash: Mapped[bytes]
    metadata_fingerprint: Mapped[bytes]
    serialization_version: Mapped[int] = mapped_column(SmallInteger)
    source_metadata: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    language: Mapped[str | None]
    language_source: Mapped[str | None]
    source_locator: Mapped[str | None]
    source_revision: Mapped[str | None]
    source_created_at: Mapped[datetime | None]
    source_updated_at: Mapped[datetime | None]
    parser_revision: Mapped[str]
    ingested_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class CorpusMembership(TenantScoped, Base):
    __tablename__ = "corpus_membership"
    __table_args__ = (
        reference("corpus", "corpus_id"),
        reference("document", "document_id"),
        Index("membership_by_document", "tenant_id", "document_id"),
    )
    corpus_id: Mapped[UUID] = mapped_column(primary_key=True)
    document_id: Mapped[UUID] = mapped_column(primary_key=True)
    active: Mapped[bool]


class ImportObservation(TenantScoped, Base):
    __tablename__ = "import_observation"
    __table_args__ = (
        reference("dataset_release", "release_id"),
        reference("corpus_membership", "corpus_id", "document_id"),
        reference("document_version", "document_id", "revision"),
    )
    event_key: Mapped[str] = mapped_column(Text(collation="C"), primary_key=True)
    release_id: Mapped[UUID]
    corpus_id: Mapped[UUID]
    document_id: Mapped[UUID]
    revision: Mapped[int]
    raw_payload_digest: Mapped[bytes | None]
    observed_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
