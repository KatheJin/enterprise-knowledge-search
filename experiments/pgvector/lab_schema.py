"""Revision and normalized source digest shared by provisioning and offline audit."""

import hashlib

from .session import HERE

REV = "lab_0001"
DDL = HERE / (REV + ".sql")


def schema_hash():
    return hashlib.sha256(DDL.read_text(encoding="utf8").encode()).digest()
