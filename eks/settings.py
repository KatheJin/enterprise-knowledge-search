"""Local application configuration. No ambient DSN or default database."""

import os
import re
from ipaddress import IPv4Network
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ROOT / ".eks-secrets"
RESERVED_PORTS = {3000, 5432, 8000, 9090}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="EKS_",
        env_file=ROOT / ".env",
        env_file_encoding="utf-8",
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
    )

    environment: Literal["development", "test"]
    db_port: int = Field(ge=1024, le=65535)
    # Compose supplies the default when this optional project override is absent.
    db_subnet: IPv4Network | None = None
    api_port: int = Field(ge=1024, le=65535)

    @model_validator(mode="after")
    def check_isolation(self) -> Self:
        if self.api_port == self.db_port or {self.db_port, self.api_port} & RESERVED_PORTS:
            raise ValueError("Choose separate, unreserved loopback ports")
        if any(
            name in os.environ
            for name in ("PGSERVICE", "PGHOSTADDR", "PGOPTIONS", "EKS_DATABASE_URL")
        ):
            raise ValueError("Conflicting database connection settings")
        return self

    @property
    def suffix(self) -> str:
        return "dev" if self.environment == "development" else "test"

    @property
    def database(self) -> str:
        return f"eks_{self.suffix}"

    @property
    def cluster_id(self) -> SecretStr:
        return read_secret("cluster_id")

    def password(self, role: Literal["runtime", "migrator"]) -> SecretStr:
        return read_secret(f"{self.suffix}_{role}")


def read_secret(name: str) -> SecretStr:
    try:
        value = (SECRETS / name).read_text(encoding="ascii")
    except (OSError, UnicodeError):
        raise ValueError("Missing or unreadable project credential") from None
    if not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("Invalid project credential")
    return SecretStr(value)
